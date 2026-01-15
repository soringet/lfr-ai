import os, io, tarfile, tempfile, json
from fastapi import FastAPI, Body
from pydantic import BaseModel
from transformers import AutoTokenizer, AutoModelForCausalLM, TextIteratorStreamer, BitsAndBytesConfig
from peft import PeftModel
from minio import Minio
from threading import Thread
import torch

from shared.config import BASE_MODEL, HF_TOKEN, MINIO_ENDPOINT, MINIO_ACCESS_KEY, MINIO_SECRET_KEY, MINIO_BUCKET_SIMS
MINIO_SECURE = os.getenv("MINIO_SECURE","0") == "1"

DEFAULT_BUCKET = MINIO_BUCKET_SIMS
ADAPTER_PREFIX = os.getenv("SERVING_ADAPTER_PREFIX","models/lora-v1/")
DEFAULT_ADAPTER_OBJECT = os.getenv("SERVING_ADAPTER_OBJECT")

app = FastAPI(title="LFR Model Serving", version="0.2.2")

_tokenizer = None
_model = None
_current_adapter = None

def get_minio():
    return Minio(MINIO_ENDPOINT, MINIO_ACCESS_KEY, MINIO_SECRET_KEY, secure=MINIO_SECURE)

def load_base():
    global _tokenizer, _model
    if _tokenizer is None or _model is None:
        print(f"Loading model: {BASE_MODEL}")
        _tokenizer = AutoTokenizer.from_pretrained(BASE_MODEL, token=HF_TOKEN, trust_remote_code=True)
        if _tokenizer.pad_token is None:
            _tokenizer.pad_token = _tokenizer.eos_token
        
        # Inceracam incarcarea pe 4-biti pentru economisire VRAM
        quant_config = None
        if torch.cuda.is_available():
            quant_config = BitsAndBytesConfig(
                load_in_4bit=True,
                bnb_4bit_compute_dtype=torch.float16,
                bnb_4bit_quant_type="nf4",
                bnb_4bit_use_double_quant=True,
            )
            print("CUDA detected, using 4-bit quantization")
        
        _model = AutoModelForCausalLM.from_pretrained(
            BASE_MODEL,
            token=HF_TOKEN,
            trust_remote_code=True,
            device_map="auto",
            quantization_config=quant_config,
            low_cpu_mem_usage=True
        )
    return _tokenizer, _model

def apply_adapter_from_minio(bucket: str, obj: str):
    global _model, _current_adapter
    m = get_minio()
    data = m.get_object(bucket, obj).read()
    tmp = tempfile.mkdtemp()
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as tar:
        tar.extractall(tmp)
    _, base = load_base()
    adapted = PeftModel.from_pretrained(base, tmp)
    _model = adapted
    _current_adapter = f"{bucket}/{obj}"
    return _current_adapter

def list_adapters(bucket: str = DEFAULT_BUCKET, prefix: str = ADAPTER_PREFIX):
    m = get_minio()
    objs = list(m.list_objects(bucket, prefix=prefix, recursive=True))
    out = []
    for o in objs:
        if not o.object_name.endswith(".tar.gz"):
            continue
        out.append({
            "bucket": bucket,
            "object": o.object_name,
            "last_modified": o.last_modified.isoformat() if o.last_modified else None,
            "size": o.size
        })
    # newest first
    out.sort(key=lambda x: x["last_modified"] or "", reverse=True)
    return out

def auto_load_latest():
    try:
        if DEFAULT_ADAPTER_OBJECT:
            return apply_adapter_from_minio(DEFAULT_BUCKET, DEFAULT_ADAPTER_OBJECT)
        adapters = list_adapters()
        if not adapters:
            return None
        latest = adapters[0]
        return apply_adapter_from_minio(latest["bucket"], latest["object"])
    except Exception:
        return None

class LoadAdapterReq(BaseModel):
    bucket: str = DEFAULT_BUCKET
    object: str

class GenerateReq(BaseModel):
    prompt: str
    max_new_tokens: int = 256
    temperature: float = 0.7
    top_p: float = 0.9
    stream: bool = False

@app.on_event("startup")
def on_start():
    load_base()
    auto_load_latest()

@app.get("/adapters")
def adapters():
    return {"items": list_adapters()}

@app.post("/adapter/load")
def adapter_load(req: LoadAdapterReq):
    cur = apply_adapter_from_minio(req.bucket, req.object)
    return {"ok": True, "adapter": cur}

@app.post("/generate")
def generate(req: GenerateReq):
    tok, model = load_base()
    inputs = tok(req.prompt, return_tensors="pt").to(model.device)
    if not req.stream:
        out = model.generate(
            **inputs,
            max_new_tokens=req.max_new_tokens,
            temperature=req.temperature,
            top_p=req.top_p,
            do_sample=True,
            eos_token_id=tok.eos_token_id,
            pad_token_id=tok.eos_token_id
        )
        text = tok.decode(out[0], skip_special_tokens=True)
        return {"text": text[len(req.prompt):].strip(), "adapter": _current_adapter}
    else:
        streamer = TextIteratorStreamer(tok, skip_prompt=True, skip_special_tokens=True)
        gen_kwargs = dict(
            **inputs,
            max_new_tokens=req.max_new_tokens,
            temperature=req.temperature,
            top_p=req.top_p,
            do_sample=True,
            eos_token_id=tok.eos_token_id,
            pad_token_id=tok.eos_token_id,
            streamer=streamer
        )
        thread = Thread(target=model.generate, kwargs=gen_kwargs)
        thread.start()
        chunks = []
        for t in streamer:
            chunks.append(t)
        return {"text": "".join(chunks).strip(), "adapter": _current_adapter}

@app.get("/health")
def health():
    return {"ok": True, "adapter": _current_adapter}
