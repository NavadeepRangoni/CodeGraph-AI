"""The real Sentence Transformers code path, using a tiny untrained model.

No download is needed. The vectors are meaningless; this checks that a model
folder with the expected files loads offline and produces normalised vectors.
"""

import json
import math
import shutil
from pathlib import Path

import pytest

from app.config import Settings
from app.rag import download_model
from app.rag.embedder import (
    MODEL_FILES, MODEL_REPOSITORY, MODEL_REVISION, ModelUnavailableError,
    SentenceTransformerEmbedder, missing_files,
)


def tiny_model(folder: Path) -> None:
    from sentence_transformers import SentenceTransformer
    from sentence_transformers.sentence_transformer import modules
    from transformers import BertConfig, BertModel, BertTokenizerFast

    base = folder.parent / "base"
    base.mkdir()
    words = ["[PAD]", "[UNK]", "[CLS]", "[SEP]", "[MASK]", "def", "login", "user"]
    (base / "vocab.txt").write_text("\n".join(words) + "\n", encoding="utf-8")
    BertTokenizerFast(vocab_file=str(base / "vocab.txt")).save_pretrained(base)
    BertModel(BertConfig(
        vocab_size=len(words), hidden_size=16, num_hidden_layers=1,
        num_attention_heads=2, intermediate_size=32)).save_pretrained(base)
    body = modules.Transformer(str(base))
    SentenceTransformer(modules=[
        body, modules.Pooling(16), modules.Normalize()]).save(
        str(folder), create_model_card=False)  # a card would query the Hub


def use_published_layout(folder: Path) -> None:
    """Rewrite the settings files in the older format the real model uses."""
    prefix = "sentence_transformers.models."
    files = {
        "modules.json": [
            {"idx": i, "name": str(i), "path": path, "type": prefix + kind}
            for i, (path, kind) in enumerate([
                ("", "Transformer"), ("1_Pooling", "Pooling"),
                ("2_Normalize", "Normalize")])],
        "1_Pooling/config.json": {
            "word_embedding_dimension": 16, "pooling_mode_cls_token": False,
            "pooling_mode_mean_tokens": True, "pooling_mode_max_tokens": False,
            "pooling_mode_mean_sqrt_len_tokens": False},
        "sentence_bert_config.json": {"max_seq_length": 256, "do_lower_case": False},
        "config_sentence_transformers.json": {
            "__version__": {"sentence_transformers": "2.0.0"}},
        "special_tokens_map.json": {
            "unk_token": "[UNK]", "sep_token": "[SEP]", "pad_token": "[PAD]",
            "cls_token": "[CLS]", "mask_token": "[MASK]"},
    }
    shutil.rmtree(folder / "2_Normalize", ignore_errors=True)  # never downloaded
    (folder / "1_Pooling").mkdir(exist_ok=True)
    for name, content in files.items():
        (folder / name).write_text(json.dumps(content), encoding="utf-8")
    shutil.copy(folder.parent / "base" / "vocab.txt", folder / "vocab.txt")


def test_downloader_asks_for_the_pinned_files_only(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import huggingface_hub

    settings = Settings(storage_dir=tmp_path)
    calls = []

    def fake(repository: str, **options) -> None:
        calls.append((repository, options))
        for name in options["allow_patterns"]:
            target = Path(options["local_dir"]) / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text("x", encoding="utf-8")

    monkeypatch.setattr(download_model, "get_settings", lambda: settings)
    monkeypatch.setattr(huggingface_hub, "snapshot_download", fake)
    monkeypatch.setenv("HF_HOME", str(tmp_path / "hf"))

    assert download_model.main() == 0 and download_model.main() == 0

    (repository, options), = calls  # the second run had nothing to do
    assert repository == MODEL_REPOSITORY and options["revision"] == MODEL_REVISION
    assert options["allow_patterns"] == list(MODEL_FILES)
    assert settings.embedding_model_dir.is_relative_to(tmp_path)


def test_loads_a_local_model_offline(tmp_path: Path) -> None:
    folder = tmp_path / "model"
    tiny_model(folder)
    embedder = SentenceTransformerEmbedder(folder)
    use_published_layout(folder)
    assert missing_files(folder) == []

    vectors = embedder.encode(["def login user", "user"])

    assert len(vectors) == 2 and len(vectors[0]) == 16
    assert math.isclose(sum(v * v for v in vectors[0]), 1.0, abs_tol=1e-5)


def test_incomplete_model_folder_is_reported(tmp_path: Path) -> None:
    embedder = SentenceTransformerEmbedder(tmp_path)

    assert missing_files(tmp_path) == list(MODEL_FILES) and not embedder.ready()
    with pytest.raises(ModelUnavailableError, match="download_model"):
        embedder.encode(["x"])
