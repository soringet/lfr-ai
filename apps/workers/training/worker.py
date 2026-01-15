import os, time, json, io, yaml, tempfile, uuid, tarfile
import redis
import wandb
from typing import List
from datasets import load_dataset, Dataset
from transformers import AutoTokenizer, AutoModelForCausalLM, TrainingArguments, Trainer, BitsAndBytesConfig
from peft import LoraConfig, get_peft_model
from shared.minio_utils import get_minio, list_objects
from shared.job_status import mark_running, mark_done, mark_error
from shared.job_log import append as log  # <-- added

from shared.config import REDIS_URL
rq = redis.Redis.from_url(REDIS_URL, decode_responses=True)

CFG_DEFAULT = "/app/configs/training/training.yaml"

def load_yaml(p: str):
    with open(p, "r", encoding="utf-8") as f:
        return yaml.safe_load(f)

def list_latest_jsonl(minio, bucket: str, prefix: str, take: int) -> List[str]:
    objs = list(list_objects(bucket, prefix))
    objs = [o for o in objs if o.object_name.endswith(".jsonl")]
    objs.sort(key=lambda x: x.last_modified, reverse=True)
    return [o.object_name for o in objs[:take]]

def download_concat_jsonl(minio, bucket: str, keys: List[str]) -> str:
    tmp = tempfile.NamedTemporaryFile(delete=False, suffix=".jsonl")
    with open(tmp.name, "wb") as f:
        for k in keys:
            f.write(minio.get_object(bucket, k).read())
    return tmp.name

def jsonl_to_dataset(path: str, max_examples: int | None) -> Dataset:
    ds = load_dataset("json", data_files=path, split="train")
    if max_examples:
        ds = ds.select(range(min(max_examples, len(ds))))
    return ds

def format_instruction(example, tokenizer, max_length=2048):
    instr = example.get("instruction","")
    inp = example.get("input","")
    out = example.get("output","")
    prompt = f"### Instruction:\n{instr}\n"
    if inp:
        prompt += f"\n### Input:\n{inp}\n"
    prompt += f"\n### Response:\n{out}\n"
    tok = tokenizer(prompt, truncation=True, max_length=max_length, padding=False)
    tok["labels"] = tok["input_ids"].copy()
    return tok

def build_tokenized(ds: Dataset, tokenizer, max_length=2048, num_proc=2) -> Dataset:
    return ds.map(lambda ex: format_instruction(ex, tokenizer, max_length),
                  batched=False, num_proc=num_proc, remove_columns=ds.column_names)

def train_lora(cfg: dict):
    base_model = os.path.expandvars(cfg["base_model"])
    hf_token = os.getenv(cfg.get("hf_token_env","HF_TOKEN")) or None

    data_cfg = cfg["data"]; out_cfg = cfg["output"]; tr = cfg["train"]; lora = cfg["lora"]

    m = get_minio()
    bucket = os.path.expandvars(data_cfg["instruct_bucket"])
    prefix = data_cfg["instruct_prefix"]
    latest = list_latest_jsonl(m, bucket, prefix, int(data_cfg["take_latest_files"]))
    if not latest:
        raise RuntimeError("No instruct JSONL files found.")
    
    # Generate run ID for this training
    run_id = uuid.uuid4().hex[:8]
    
    # Initialize W&B tracking
    wandb.init(
        project=os.getenv("WANDB_PROJECT", "lfr-ai-nuclear-models"),
        name=f"lora-{run_id}",
        config={
            # Model config
            "base_model": base_model,
            "strategy": cfg.get("strategy", "lora"),
            # LoRA config
            "lora_r": lora["r"],
            "lora_alpha": lora["alpha"],
            "lora_dropout": lora["dropout"],
            "target_modules": lora.get("target_modules", []),
            # Training config
            "learning_rate": tr["lr"],
            "per_device_batch_size": tr["per_device_batch_size"],
            "grad_accum": tr["grad_accum"],
            "effective_batch_size": tr["per_device_batch_size"] * tr["grad_accum"],
            "max_steps": tr["max_steps"],
            "warmup_steps": tr["warmup_steps"],
            "max_examples": tr.get("max_examples"),
            "num_proc": tr.get("num_proc", 2),
            # Data config
            "num_instruct_files": len(latest),
            "instruct_files": latest,
        },
        tags=["nuclear", "lfr", "lead-cooled-reactor", "qlora", "4bit"],
    )

    jsonl_path = download_concat_jsonl(m, bucket, latest)
    ds = jsonl_to_dataset(jsonl_path, tr.get("max_examples"))

    tokenizer = AutoTokenizer.from_pretrained(base_model, use_auth_token=hf_token, trust_remote_code=True)
    if tokenizer.pad_token is None: tokenizer.pad_token = tokenizer.eos_token

    tokenized = build_tokenized(ds, tokenizer, max_length=2048, num_proc=int(tr.get("num_proc",2)))

    bnb_config = BitsAndBytesConfig(load_in_4bit=True, bnb_4bit_use_double_quant=True,
                                    bnb_4bit_quant_type="nf4", bnb_4bit_compute_dtype="float16")

    model = AutoModelForCausalLM.from_pretrained(
        base_model, use_auth_token=hf_token, trust_remote_code=True,
        quantization_config=bnb_config, device_map="auto"
    )

    peft_cfg = LoraConfig(
        r=int(lora["r"]), lora_alpha=int(lora["alpha"]),
        lora_dropout=float(lora["dropout"]),
        target_modules=lora.get("target_modules", None),
        task_type="CAUSAL_LM", bias="none"
    )
    model = get_peft_model(model, peft_cfg)

    # run_id already created above for W&B
    out_dir = f"/tmp/lora-{run_id}"
    os.makedirs(out_dir, exist_ok=True)

    args = TrainingArguments(
        output_dir=out_dir,
        per_device_train_batch_size=int(tr["per_device_batch_size"]),
        gradient_accumulation_steps=int(tr["grad_accum"]),
        learning_rate=float(tr["lr"]),
        warmup_steps=int(tr["warmup_steps"]),
        max_steps=int(tr["max_steps"]),
        logging_steps=20, save_steps=int(tr["save_every"]),
        report_to=["wandb"], optim="adamw_torch", fp16=True
    )

    trainer = Trainer(model=model, args=args, train_dataset=tokenized, tokenizer=tokenizer)
    trainer.train()

    tar_buf = io.BytesIO()
    with tarfile.open(fileobj=tar_buf, mode="w:gz") as tar:
        for root, _, files in os.walk(out_dir):
            for fn in files:
                p = os.path.join(root, fn)
                tar.add(p, arcname=os.path.relpath(p, out_dir))
    tar_buf.seek(0)

    out_bucket = os.path.expandvars(out_cfg["bucket"]); out_prefix = out_cfg["prefix"]
    obj = f"{out_prefix}lora_{run_id}.tar.gz"
    # getvalue() is safe here; buffer already in memory
    m.put_object(out_bucket, obj, tar_buf, length=len(tar_buf.getvalue()), content_type="application/gzip")
    
    # Log final metrics and finish W&B run
    wandb.log({
        "final_adapter_object": obj,
        "final_adapter_size_mb": len(tar_buf.getvalue()) / (1024 * 1024),
        "training_completed": True,
    })
    wandb.finish()

    return {"adapter_object": obj, "steps": int(tr["max_steps"]), "files_used": latest}

def main():
    print("Training worker (QLoRA 4-bit) started.")
    while True:
        job = rq.brpop("jobs:training", timeout=5)
        if not job:
            time.sleep(1)
            continue
        _, body = job
        j = json.loads(body); job_id = j.get("job_id","?")
        try:
            mark_running(job_id)
            # --- LOG HOOKS ADDED ---
            log(job_id, "training: loading config and dataset")
            cfg = load_yaml(j["payload"].get("config_path", CFG_DEFAULT))
            res = train_lora(cfg)
            log(job_id, f"training: finished -> {res['adapter_object']}")
            # --- END LOG HOOKS ---
            mark_done(job_id, res)
            print(f"[TRAIN OK] {job_id} -> {res['adapter_object']}")
        except Exception as e:
            mark_error(job_id, str(e))
            print(f"[TRAIN ERR] {job_id}: {e}")

if __name__ == "__main__":
    main()
