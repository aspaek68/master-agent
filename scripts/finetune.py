"""Fine-tuning léger (LoRA) avec Unsloth — optionnel, pour spécialiser un petit modèle.

Usage (Linux + GPU recommandé) :
  pip install unsloth
  python scripts/finetune.py --data data/training.jsonl --base unsloth/Llama-3.2-3B-Instruct
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--data", required=True, help="JSONL avec champs 'instruction' et 'output'")
    parser.add_argument("--base", default="unsloth/Llama-3.2-3B-Instruct")
    parser.add_argument("--out", default="models/master-finetuned")
    args = parser.parse_args()

    try:
        from unsloth import FastLanguageModel
    except ImportError:
        print("Unsloth non installé. pip install unsloth (Linux + CUDA requis).")
        return

    import torch
    from datasets import Dataset
    from trl import SFTTrainer
    from transformers import TrainingArguments

    model, tokenizer = FastLanguageModel.from_pretrained(
        model_name=args.base, max_seq_length=2048, load_in_4bit=True
    )
    model = FastLanguageModel.get_peft_model(model, r=16, target_modules=["q_proj", "k_proj", "v_proj", "o_proj"])

    rows = [json.loads(l) for l in Path(args.data).read_text(encoding="utf-8").splitlines() if l.strip()]
    ds = Dataset.from_list(rows)

    trainer = SFTTrainer(
        model=model,
        tokenizer=tokenizer,
        train_dataset=ds,
        dataset_text_field="output",
        max_seq_length=2048,
        args=TrainingArguments(per_device_train_batch_size=2, num_train_epochs=1, output_dir=args.out),
    )
    trainer.train()
    model.save_pretrained(args.out)
    tokenizer.save_pretrained(args.out)
    print(f"Modèle sauvegardé dans {args.out}")


if __name__ == "__main__":
    main()