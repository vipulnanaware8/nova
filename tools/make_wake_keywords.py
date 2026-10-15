"""Regenerate the phone's wake-word list (mobile/modules/nova-phone/android/src/main/assets/kws/keywords.txt).

Usage: python make_wake_keywords.py <folder with sentencepiece> <kws model folder with bpe.model> <out file> "HEY NOVA,HEY NOAH,..."
The model is sherpa-onnx-kws-zipformer-gigaspeech-3.3M-2024-01-01 (NOT the "-mobile" export, which fails
with sherpa-onnx 1.13.8). Spelling variants catch Indian-English pronunciations; the PC re-checks every clip.
"""
import sys; sys.stdout.reconfigure(encoding='utf-8'); sys.path.insert(0, sys.argv[1])
import sentencepiece as spm
sp = spm.SentencePieceProcessor(model_file=sys.argv[2] + '/bpe.model')
variants = sys.argv[4].split(',')
lines = [f"{' '.join(sp.encode(v, out_type=str))} @{v.replace(' ', '_')}" for v in variants]
open(sys.argv[3], 'w', encoding='utf-8').write('\n'.join(lines) + '\n')
print('\n'.join(lines))
