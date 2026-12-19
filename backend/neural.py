"""Independent inference adapter for the public kk9293 TAB checkpoint.

No upstream inference/training code is imported. Weights are external assets.
The image encoder runs once per system; decoding reuses its feature memory.
"""
from pathlib import Path
import json
import time


class TabModel:
    def __init__(self, directory):
        import torch
        import timm
        from torch import nn
        torch.set_num_threads(4)
        self.torch = torch
        data = torch.load(Path(directory) / 'best.pt', map_location='cpu', weights_only=True)
        config = data['config']
        self.args = a = config['args']
        self.vocab = data['vocab']
        self.names = {v: k for k, v in self.vocab.items()}
        self.branches = config['branchVocab']['tokenIdsByBranch']
        net = nn.Module()
        net.encoder = nn.Module()
        net.encoder.backbone = timm.create_model(a['convnext_model'], pretrained=False, features_only=True, in_chans=1, out_indices=(a['convnext_out_index'],))
        hidden = a['hidden_size']
        net.encoder.projection = nn.Conv2d(net.encoder.backbone.feature_info.channels()[0], hidden, 1)
        net.encoder.row_embedding = nn.Embedding(128, hidden)
        net.encoder.col_embedding = nn.Embedding(512, hidden)
        net.embedding = nn.Embedding(len(self.vocab), hidden)
        net.token_position = nn.Embedding(a['max_seq_len'], hidden)
        layer = nn.TransformerDecoderLayer(hidden, a['attention_heads'], a['feedforward_size'], a['dropout'], batch_first=True, norm_first=True)
        net.decoder = nn.TransformerDecoder(layer, a['decoder_layers'])
        net.branch_projection = nn.Linear(hidden, len(self.branches))
        net.branch_heads = nn.ModuleDict({name: nn.Linear(hidden, len(ids)) for name, ids in self.branches.items()})
        net.load_state_dict(data['model'], strict=True)
        self.net = net.eval()
        del data

    def read(self, image, max_seconds=90):
        from PIL import Image, ImageOps
        import numpy as np
        t, net, a = self.torch, self.net, self.args
        canvas = Image.new('L', (a['width'], a['height']), 255)
        canvas.paste(ImageOps.contain(image.convert('L'), canvas.size, Image.Resampling.LANCZOS), (0, 0))
        tensor = t.from_numpy(1 - np.asarray(canvas, dtype=np.float32) / 255)[None, None]
        started = time.monotonic()
        with t.inference_mode():
            enc = net.encoder
            features = enc.projection(enc.backbone(tensor)[0])
            rows, cols = features.shape[-2:]
            row_ids = t.arange(rows).repeat_interleave(cols)
            col_ids = t.arange(cols).repeat(rows)
            memory = features.flatten(2).transpose(1, 2) + (enc.row_embedding(row_ids) + enc.col_embedding(col_ids))[None]
            ids, confidence = [self.vocab['<BOS>']], []
            for _ in range(a['max_seq_len'] - 1):
                if time.monotonic() - started > max_seconds:
                    return {'tokens': [self.names[i] for i in ids[1:]], 'complete': False, 'confidence': confidence, 'reason': '单行识别超时'}
                length = len(ids)
                inputs = net.embedding(t.tensor([ids])) + net.token_position(t.arange(length))[None]
                mask = t.triu(t.ones(length, length, dtype=t.bool), diagonal=1)
                state = net.decoder(inputs, memory, tgt_mask=mask)[:, -1]
                logits = t.full((len(self.vocab),), -10000.)
                for name, indexes in self.branches.items():
                    logits[indexes] = net.branch_heads[name](state)[0]
                logits[self.vocab['<PAD>']] = -10000
                logits[self.vocab['<BOS>']] = -10000
                probs = logits.softmax(0)
                token = int(probs.argmax())
                if token == self.vocab['<EOS>']:
                    return {'tokens': [self.names[i] for i in ids[1:]], 'complete': True, 'confidence': confidence}
                ids.append(token)
                confidence.append(float(probs[token]))
        return {'tokens': [self.names[i] for i in ids[1:]], 'complete': False, 'confidence': confidence, 'reason': '识别结果截断'}
