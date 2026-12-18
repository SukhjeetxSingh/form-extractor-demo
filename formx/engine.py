
"""Local vision-language model wrapper (Qwen3-VL / Qwen2.5-VL). Heavy imports happen lazily."""
import os
from . import core


class FatalEngineError(RuntimeError):
    pass


def load(model_id, quant="4bit"):
    if os.environ.get("FORMX_FAKE") == "1":
        from .fake_engine import FakeEngine
        return FakeEngine()
    try:
        import torch
        import transformers
        from transformers import AutoProcessor, BitsAndBytesConfig
    except Exception as e:
        raise FatalEngineError(f"Missing packages: {e}")
    if not torch.cuda.is_available():
        raise FatalEngineError("No GPU found. In Colab: Runtime > Change runtime type > T4 GPU, then restart.")
    kw = {"device_map": "auto", "attn_implementation": "sdpa"}
    if quant == "4bit":
        kw["quantization_config"] = BitsAndBytesConfig(load_in_4bit=True, bnb_4bit_quant_type="nf4",
                                                       bnb_4bit_compute_dtype=torch.float16)
    elif quant == "8bit":
        kw["quantization_config"] = BitsAndBytesConfig(load_in_8bit=True)
    else:
        kw["torch_dtype"] = torch.float16
    try:
        if "qwen3-vl" in model_id.lower():
            cls, pk = transformers.Qwen3VLForConditionalGeneration, {}
        else:
            cls = transformers.Qwen2_5_VLForConditionalGeneration
            pk = {"min_pixels": 256 * 28 * 28, "max_pixels": 2000 * 28 * 28}
        model = cls.from_pretrained(model_id, **kw)
        proc = AutoProcessor.from_pretrained(model_id, **pk)
    except Exception as e:
        raise FatalEngineError(f"Could not load model {model_id}: {e}")
    proc.tokenizer.padding_side = "left"
    model.eval()
    return Engine(model, proc)


class Engine:
    def __init__(self, model, proc):
        self.model, self.proc = model, proc

    def read(self, pages, max_new_tokens=1100, prompt=None):
        """pages: list of PIL images. Returns [{'text', 'token_ends', 'probs'}]."""
        import torch
        from transformers import LogitsProcessor, LogitsProcessorList
        from . import learn

        class Rec(LogitsProcessor):
            def __init__(self):
                self.p = []

            def __call__(self, input_ids, scores):
                self.p.append(torch.softmax(scores.float(), dim=-1).max(dim=-1).values.cpu())
                return scores

        msgs = [{"role": "user", "content": [{"type": "image"}, {"type": "text", "text": prompt or core.build_prompt(learn.hints())}]}]
        text = self.proc.apply_chat_template(msgs, tokenize=False, add_generation_prompt=True)
        inputs = self.proc(text=[text] * len(pages), images=pages, padding=True, return_tensors="pt").to(self.model.device)
        rec = Rec()
        with torch.inference_mode():
            out = self.model.generate(**inputs, max_new_tokens=max_new_tokens, do_sample=False, temperature=None,
                                      top_p=None, top_k=None, logits_processor=LogitsProcessorList([rec]))
        gen = out[:, inputs["input_ids"].shape[1]:].cpu()
        probs = torch.stack(rec.p, dim=1) if rec.p else torch.zeros((len(pages), 0))
        tok = self.proc.tokenizer
        stop = {i for i in (tok.eos_token_id, tok.pad_token_id, tok.convert_tokens_to_ids("<|im_end|>")) if i is not None}
        res = []
        for b in range(gen.shape[0]):
            ids = []
            for t in gen[b].tolist():
                if t in stop:
                    break
                ids.append(t)
            ends = [len(tok.decode(ids[: i + 1], skip_special_tokens=True, clean_up_tokenization_spaces=False))
                    for i in range(len(ids))]
            pr = probs[b, : len(ids)].tolist()
            res.append({"text": tok.decode(ids, skip_special_tokens=True, clean_up_tokenization_spaces=False),
                        "token_ends": ends, "probs": pr + [1.0] * (len(ids) - len(pr))})
        del inputs, out
        return res


def free_gpu():
    try:
        import torch
        torch.cuda.empty_cache()
    except Exception:
        pass


def is_oom(e):
    return "out of memory" in str(e).lower() or e.__class__.__name__ == "OutOfMemoryError"
