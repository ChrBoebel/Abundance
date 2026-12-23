"""Translate a bounded German search query locally with a pinned Marian model.

The server never fetches weights. The English query is an additional retrieval
input. It must not replace the original question or translate paper metadata.
"""

from __future__ import annotations

import argparse
import importlib
import json
import os
import sys
from pathlib import Path

import numpy as np

from .scholar_multilingual import verify_artifacts

REVISION = "399dfd68706739fffd503f876093e455ae268a06"
REPOSITORY = f"https://huggingface.co/Xenova/opus-mt-de-en/resolve/{REVISION}"
ENCODER = "onnx/encoder_model_quantized.onnx"
DECODER = "onnx/decoder_model_merged_quantized.onnx"
FILES = {
    ENCODER: "4cedda8f8c89b72a42b3c6cd1e7a27f2de24457093e3bf80cb3e46829641fcd8",
    DECODER: "4712800584b2d77c2f9e620bf29523e2b20b62f65ade5011ee01780e2b0ea5d3",
    "source.spm": "bbd1f495eea99c8e21ae086d9146e0fa7b096c3dfdd9ba07ab8b631889df5c9b",
    "target.spm": "678f2a1177d8389f67b66299762dcc4fc567e89b07e212ba91b0c56daecf47ce",
    "vocab.json": "d5acea957b265a78554999144459c5e391e0df525864edc8287bc090290baa44",
}
EOS = 0
UNKNOWN = 1
START = 58100  # Shared pad and decoder start ID, excluded from predictions.
MAX_INPUT = 80
MAX_OUTPUT = 64


def model_directory() -> Path:
    """Return the directory used by the installer and catalog."""
    return Path(
        os.getenv(
            "SCHOLAR_TRANSLATION_DIR", Path.home() / ".cache/abundance/models/de-en"
        )
    )


class Translator:
    """Decode German questions on CPU, with one request-local attention cache."""

    def __init__(self, directory: Path, *, download: bool = False) -> None:
        """Verify the complete bundle before loading either model."""
        verify_artifacts(directory, REPOSITORY, FILES, download=download)
        sp = importlib.import_module("sentencepiece")
        ort = importlib.import_module("onnxruntime")
        self.vocab: dict[str, int] = json.loads((directory / "vocab.json").read_text())
        self.tokens = {n: piece for piece, n in self.vocab.items()}
        self.source = sp.SentencePieceProcessor(
            model_file=str(directory / "source.spm")
        )
        self.target = sp.SentencePieceProcessor(
            model_file=str(directory / "target.spm")
        )
        options = ort.SessionOptions()
        options.intra_op_num_threads = 1
        options.inter_op_num_threads = 1
        options.add_session_config_entry("session.intra_op.allow_spinning", "0")
        self.encoder, self.decoder = (
            ort.InferenceSession(
                str(directory / name), options, providers=["CPUExecutionProvider"]
            )
            for name in (ENCODER, DECODER)
        )

    def translate(self, query: str) -> str:
        """Return a complete translation or reject the pass instead of truncating."""
        if not query.strip() or len(query) > 256:
            raise ValueError("Invalid input length")
        pieces = self.source.encode(query, out_type=str)
        if not pieces or len(pieces) >= MAX_INPUT:
            raise ValueError("Invalid input token count")
        ids = np.array(
            [[self.vocab.get(piece, UNKNOWN) for piece in pieces] + [EOS]],
            dtype=np.int64,
        )
        mask = np.ones_like(ids)
        state = self.encoder.run(None, {"input_ids": ids, "attention_mask": mask})[0]
        # The merged ONNX decoder expects eight 64-dimensional heads even
        # on the initial step with an empty key/value history.
        cache = {
            item.name: np.empty((1, 8, 0, 64), dtype=np.float32)
            for item in self.decoder.get_inputs()
            if item.name.startswith("past_key_values.")
        }
        outputs = self.decoder.get_outputs()[1:]
        last = START
        decoded: list[str] = []
        for step in range(min(MAX_OUTPUT, 2 * ids.size + 10)):
            logits, *states = self.decoder.run(
                None,
                {
                    "input_ids": np.array([[last]], dtype=np.int64),
                    "encoder_attention_mask": mask,
                    "encoder_hidden_states": state,
                    "use_cache_branch": np.array([bool(step)]),
                    **cache,
                },
            )
            last = int(logits[0, -1, :START].argmax())
            if last == EOS:
                text = " ".join(self.target.decode(decoded).split())
                if text and len(text) <= 256:
                    return text
                break
            if last == UNKNOWN:
                break
            decoded.append(self.tokens[last])
            # Encoder keys and values are fixed after step zero. Later
            # decoder calls can emit empty placeholders for those tensors.
            for output, tensor in zip(outputs, states, strict=True):
                if not step or ".encoder." not in output.name:
                    cache[output.name.replace("present.", "past_key_values.")] = tensor
        raise ValueError("Incomplete translation")


def main() -> None:
    """Install or verify the pinned model and run one local smoke query."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--download", action="store_true", help="Download missing weights."
    )
    model = Translator(model_directory(), download=parser.parse_args().download)
    sys.stdout.write(model.translate("Wie funktionieren große Sprachmodelle?") + "\n")


if __name__ == "__main__":
    main()
