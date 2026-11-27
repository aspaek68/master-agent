"""Notebook de fine-tuning (à copier dans Google Colab / Kaggle).

Étapes :
1. Ouvrir https://colab.research.google.com
2. Runtime → Change runtime type → GPU (T4 gratuit)
3. Coller ce code dans une cellule
4. Uploader votre dataset (training.jsonl) via l'icône dossier
"""
# %% [markdown]
# # Fine-tuning LoRA avec Unsloth (gratuit sur Colab)

# %%
!pip install unsloth trl datasets -q

# %%
from unsloth import FastLanguageModel
import json
from datasets import Dataset

model, tokenizer = FastLanguageModel.from_pretrained(
    model_name="unsloth/Llama-3.2-3B-Instruct",
    max_seq_length=2048,
    load_in_4bit=True,
)
model = FastLanguageModel.get_peft_model(model, r=16, target_modules=["q_proj","k_proj","v_proj","o_proj"])

# Charger le dataset (format JSONL: {"instruction": "...", "output": "..."})
rows = [json.loads(l) for l in open("training.jsonl") if l.strip()]
ds = Dataset.from_list(rows)

from trl import SFTTrainer
from transformers import TrainingArguments

trainer = SFTTrainer(
    model=model, tokenizer=tokenizer, train_dataset=ds,
    dataset_text_field="output", max_seq_length=2048,
    args=TrainingArguments(per_device_train_batch_size=2, num_train_epochs=1, output_dir="out"),
)
trainer.train()
model.save_pretrained("out")
tokenizer.save_pretrained("out")
print("Modèle fine-tuné sauvegardé dans ./out")