import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import pandas as pd
import yaml

import importlib


worker = importlib.import_module("apps.workers.normalization.worker")


class DummyMinio:
    def __init__(self):
        self.put_calls = []

    def bucket_exists(self, bucket):
        return True

    def make_bucket(self, bucket):
        return None

    def get_object(self, bucket, object_name):
        raise FileNotFoundError(object_name)

    def put_object(self, bucket, object_name, data, length, content_type):
        self.put_calls.append(
            {
                "bucket": bucket,
                "object_name": object_name,
                "length": length,
                "content_type": content_type,
            }
        )


class DummyObj:
    def __init__(self, name: str):
        self.object_name = name


class NormalizationWorkerTests(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmpdir.cleanup)
        self._orig_cfg_path = worker.CFG_PATH
        self._orig_bucket_raw = worker.BUCKET_RAW

    def tearDown(self):
        worker.CFG_PATH = self._orig_cfg_path
        worker.BUCKET_RAW = self._orig_bucket_raw

    def test_process_all_reads_from_raw_bucket(self):
        cfg_path = Path(self.tmpdir.name) / "schema_map.yaml"
        cfg_payload = {
            "output_object": "tables/test.csv",
            "columns": {
                "run_id": [],
                "core_temp_C": [],
                "flow_velocity_m_s": [],
                "power_MW": [],
                "material": [],
            },
            "defaults": {"material": "lead"},
            "rules": {
                "drop_if_missing_any": ["core_temp_C", "flow_velocity_m_s", "power_MW"]
            },
        }
        cfg_path.write_text(yaml.safe_dump(cfg_payload), encoding="utf-8")
        worker.CFG_PATH = str(cfg_path)
        worker.BUCKET_RAW = "raw-source"

        dummy_minio = DummyMinio()
        sample_table = pd.DataFrame(
            {
                "core_temp_C": [650],
                "flow_velocity_m_s": [0.5],
                "power_MW": [100],
            }
        )

        with mock.patch.object(
            worker, "list_objects", return_value=[DummyObj("text/sample.txt")]
        ) as list_mock, mock.patch.object(
            worker, "get_object_bytes", return_value=b"data"
        ) as get_mock, mock.patch.object(
            worker, "text_to_tables", return_value=[sample_table]
        ), mock.patch.object(
            worker, "get_minio", return_value=dummy_minio
        ), mock.patch.dict(
            os.environ, {"MINIO_BUCKET_PROCESSED": "processed-target"}, clear=False
        ):
            result = worker.process_all()

        self.assertEqual(
            list_mock.call_args[0][0],
            worker.BUCKET_RAW,
            "list_objects should use the raw bucket",
        )
        self.assertEqual(
            get_mock.call_args[0][0],
            worker.BUCKET_RAW,
            "get_object_bytes should use the raw bucket",
        )
        self.assertEqual(result["normalized_to"], "tables/test.csv")
        self.assertTrue(
            dummy_minio.put_calls,
            "processed tables should be uploaded to the processed bucket",
        )
        self.assertEqual(
            dummy_minio.put_calls[0]["bucket"],
            "processed-target",
            "results should be persisted to the processed bucket",
        )


if __name__ == "__main__":
    unittest.main()
