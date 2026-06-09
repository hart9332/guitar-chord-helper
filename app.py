# -*- coding: utf-8 -*-
"""
Guitar Chord Helper
====================
ギタリスト向け コード打ち込み・作曲アシスタント

- キー/スケールを選ぶと、音楽理論に基づいたコード群（ダイアトニック / セカンダリードミナント /
  借用コード / 裏コード）をボタンで表示
- 装飾（Base / 7th / sus4 / add9）でコードの響きをカスタマイズ
- ボタンのポチポチ入力 or テキスト入力でコード進行を構築
- ギターらしいボイシング（ダブルルート・ストラム・ベロシティのゆらぎ）でMIDI化
- chord_progression.mid としてダウンロード
"""

import io
import re
import wave
import random

import numpy as np
import streamlit as st
import mido
from mido import Message, MidiFile, MidiTrack, MetaMessage, bpm2tempo

# ---------------------------------------------------------------------------
# 音名 / 音楽理論データ
# ---------------------------------------------------------------------------
SHARP_NAMES = ['C', 'C#', 'D', 'D#', 'E', 'F', 'F#', 'G', 'G#', 'A', 'A#', 'B']
FLAT_NAMES  = ['C', 'Db', 'D', 'Eb', 'E', 'F', 'Gb', 'G', 'Ab', 'A', 'Bb', 'B']

# キー選択用（表示名, ルートのピッチクラス）
KEY_OPTIONS = [
    ('C',        0),
    ('C# / Db',  1),
    ('D',        2),
    ('D# / Eb',  3),
    ('E',        4),
    ('F',        5),
    ('F# / Gb',  6),
    ('G',        7),
    ('G# / Ab',  8),
    ('A',        9),
    ('A# / Bb', 10),
    ('B',       11),
]

# フラット表記が好ましいルート（調号の慣習）
FLAT_PREFERRED = {1, 3, 5, 8, 10}

MAJOR_SCALE = [0, 2, 4, 5, 7, 9, 11]
NAT_MINOR_SCALE = [0, 2, 3, 5, 7, 8, 10]

# 度数ラベルと各ダイアトニックコードの基本クオリティ（トライアド / 7th）
MAJOR_DEGREES = ['I', 'ii', 'iii', 'IV', 'V', 'vi', 'vii°']
MAJOR_TRIAD_QUAL = ['', 'm', 'm', '', '', 'm', 'dim']
MAJOR_7TH_QUAL   = ['maj7', 'm7', 'm7', 'maj7', '7', 'm7', 'm7b5']

MINOR_DEGREES = ['i', 'ii°', '♭III', 'iv', 'v', '♭VI', '♭VII']
MINOR_TRIAD_QUAL = ['m', 'dim', '', 'm', 'm', '', '']
MINOR_7TH_QUAL   = ['m7', 'm7b5', 'maj7', 'm7', 'm7', 'maj7', '7']

# ---------------------------------------------------------------------------
# コードのクオリティ（サフィックス） -> ルートからの音程(半音)
# ---------------------------------------------------------------------------
SUFFIX_INTERVALS = {
    '':        [0, 4, 7],
    'maj':     [0, 4, 7],
    'M':       [0, 4, 7],
    'm':       [0, 3, 7],
    'min':     [0, 3, 7],
    '-':       [0, 3, 7],
    'dim':     [0, 3, 6],
    '°':       [0, 3, 6],
    'aug':     [0, 4, 8],
    '+':       [0, 4, 8],
    '5':       [0, 7],
    'sus2':    [0, 2, 7],
    'sus4':    [0, 5, 7],
    'sus':     [0, 5, 7],
    '6':       [0, 4, 7, 9],
    'm6':      [0, 3, 7, 9],
    '69':      [0, 4, 7, 9, 14],
    '7':       [0, 4, 7, 10],
    'maj7':    [0, 4, 7, 11],
    'M7':      [0, 4, 7, 11],
    'm7':      [0, 3, 7, 10],
    'min7':    [0, 3, 7, 10],
    'mmaj7':   [0, 3, 7, 11],
    'mM7':     [0, 3, 7, 11],
    'dim7':    [0, 3, 6, 9],
    '°7':      [0, 3, 6, 9],
    'm7b5':    [0, 3, 6, 10],
    'm7-5':    [0, 3, 6, 10],
    'ø':       [0, 3, 6, 10],
    'aug7':    [0, 4, 8, 10],
    '7#5':     [0, 4, 8, 10],
    '7sus4':   [0, 5, 7, 10],
    '9':       [0, 4, 7, 10, 14],
    'maj9':    [0, 4, 7, 11, 14],
    'm9':      [0, 3, 7, 10, 14],
    'add9':    [0, 4, 7, 14],
    'madd9':   [0, 3, 7, 14],
    'maj7add9':[0, 4, 7, 11, 14],
    'm7add9':  [0, 3, 7, 10, 14],
    '7add9':   [0, 4, 7, 10, 14],
    'dimadd9': [0, 3, 6, 14],
    'dim7add9':[0, 3, 6, 9, 14],
    'm7b5add9':[0, 3, 6, 10, 14],
    'augadd9': [0, 4, 8, 14],
    'aug7add9':[0, 4, 8, 10, 14],
    'sus4add9':[0, 5, 7, 14],
    '7sus4add9':[0, 5, 7, 10, 14],
}

ROOT_PC = {'C': 0, 'D': 2, 'E': 4, 'F': 5, 'G': 7, 'A': 9, 'B': 11}


# ---------------------------------------------------------------------------
# ヘルパー
# ---------------------------------------------------------------------------
def use_flats_for(root_pc: int, is_minor: bool) -> bool:
    """そのキーでフラット表記を使うべきか判定。マイナーは平行調(長3度上)で判断。"""
    target = (root_pc + 3) % 12 if is_minor else root_pc % 12
    return target in FLAT_PREFERRED


def spell(pc: int, use_flats: bool) -> str:
    return (FLAT_NAMES if use_flats else SHARP_NAMES)[pc % 12]


def decorate(suffix: str, deco: str) -> str:
    """基本サフィックスに装飾を適用して最終サフィックスを返す。"""
    if deco == 'Base':
        return suffix
    if deco == 'add9':
        # 既に9thを含むものはそのまま
        if 'add9' in suffix or suffix in ('9', 'maj9', 'm9', '69'):
            return suffix
        return suffix + 'add9'
    if deco == '7th':
        if suffix in ('', 'maj', 'M'):
            return 'maj7'
        if suffix in ('m', 'min', '-'):
            return 'm7'
        if suffix in ('dim', '°'):
            return 'dim7'
        if suffix in ('aug', '+'):
            return 'aug7'
        return suffix  # 既に7thあり
    if deco == 'sus4':
        has_seventh = '7' in suffix
        return '7sus4' if has_seventh else 'sus4'
    return suffix


def parse_chord(symbol: str):
    """'Dm7' のような表記を (root_pc, intervals, normalized_symbol, ok) に分解。"""
    if symbol is None:
        return None
    sym = symbol.strip().replace('♭', 'b').replace('♯', '#')
    if not sym:
        return None
    m = re.match(r'^([A-Ga-g])([#b]*)(.*)$', sym)
    if not m:
        return (0, [0, 4, 7], symbol, False)
    letter, acc, suffix = m.group(1).upper(), m.group(2), m.group(3)
    pc = ROOT_PC[letter]
    for ch in acc:
        pc += 1 if ch == '#' else -1
    pc %= 12

    intervals = SUFFIX_INTERVALS.get(suffix)
    ok = intervals is not None
    if not ok:
        # ざっくり正規化を試みる
        alt = suffix.replace('M', 'maj').replace('min', 'm').replace('-5', 'b5')
        intervals = SUFFIX_INTERVALS.get(alt)
        ok = intervals is not None
    if not ok:
        intervals = [0, 4, 7]  # 不明なら長三和音にフォールバック
    return (pc, intervals, sym, ok)


# ===========================================================================
# ギターの指板（弦・フレット）に基づくリアルなボイシング
# ===========================================================================
# 開放弦のMIDIノート（レギュラーチューニング、Cubase等のDAW基準）
#   6弦 E1=40, 5弦 A1=45, 4弦 D2=50, 3弦 G2=55, 2弦 B2=59, 1弦 E3=64
# リストは [6弦, 5弦, 4弦, 3弦, 2弦, 1弦] の順
STRINGS = [40, 45, 50, 55, 59, 64]
OPEN_PC = [s % 12 for s in STRINGS]  # 各弦の開放ピッチクラス
N = None  # ミュート/弾かない弦

# --- ムーバブル・フォーム（バレーコード）テンプレート ---
# barre(最低ルートのフレット)からの相対フレット。6=6弦ルート系, 5=5弦ルート系。
# ※sus4は長3度を押さえる弦を +1、add9は重複音の弦を9度へ変更…と、
#   実際のギターフォームに沿った形でテンプレート化している。
SHAPES = {
    'maj':   {6: [0, 2, 2, 1, 0, 0], 5: [N, 0, 2, 2, 2, 0]},   # E / A フォーム
    'm':     {6: [0, 2, 2, 0, 0, 0], 5: [N, 0, 2, 2, 1, 0]},   # Em / Am フォーム
    '7':     {6: [0, 2, 0, 1, 0, 0], 5: [N, 0, 2, 0, 2, 0]},   # E7 / A7
    'maj7':  {6: [0, 2, 1, 1, 0, 0], 5: [N, 0, 2, 1, 2, 0]},   # Emaj7 / Amaj7
    'm7':    {6: [0, 2, 0, 0, 0, 0], 5: [N, 0, 2, 0, 1, 0]},   # Em7 / Am7
    'm7b5':  {6: [0, 1, 0, 0, N, N], 5: [N, 0, 1, 0, 1, N]},   # ハーフディミニッシュ
    'sus4':  {6: [0, 2, 2, 2, 0, 0], 5: [N, 0, 2, 2, 3, 0]},   # 3度を+1して4度に
    '7sus4': {6: [0, 2, 0, 2, 0, 0], 5: [N, 0, 2, 0, 3, 0]},
    'add9':  {6: [0, 2, 2, 1, 0, 2], 5: [N, 0, 2, 4, 2, 0]},   # 重複音の弦を9度へ
    'madd9': {6: [0, 2, 2, 0, 0, 2], 5: [N, 0, 2, 4, 1, 0]},
    '6':     {6: [0, 2, 2, 1, 2, 0], 5: [N, 0, 2, 2, 2, 2]},
    'm6':    {6: [0, 2, 2, 0, 2, 0], 5: [N, 0, 2, 2, 1, 2]},
    'sus2':  {6: None,               5: [N, 0, 2, 2, 0, 0]},
}

# --- 開放弦を活かしたオープンコード（Lowポジション優先で使用） ---
# キー: (ルートのピッチクラス, クオリティ) -> [6弦..1弦] の絶対フレット
OPEN_CHORDS = {
    (0, 'maj'): [N, 3, 2, 0, 1, 0], (9, 'maj'): [N, 0, 2, 2, 2, 0],
    (7, 'maj'): [3, 2, 0, 0, 0, 3], (4, 'maj'): [0, 2, 2, 1, 0, 0],
    (2, 'maj'): [N, N, 0, 2, 3, 2],
    (9, 'm'):   [N, 0, 2, 2, 1, 0], (4, 'm'):   [0, 2, 2, 0, 0, 0],
    (2, 'm'):   [N, N, 0, 2, 3, 1],
    (0, '7'):   [N, 3, 2, 3, 1, 0], (9, '7'):   [N, 0, 2, 0, 2, 0],
    (7, '7'):   [3, 2, 0, 0, 0, 1], (4, '7'):   [0, 2, 0, 1, 0, 0],
    (2, '7'):   [N, N, 0, 2, 1, 2], (11, '7'):  [N, 2, 1, 2, 0, 2],
    (0, 'maj7'): [N, 3, 2, 0, 0, 0], (9, 'maj7'): [N, 0, 2, 1, 2, 0],
    (7, 'maj7'): [3, 2, 0, 0, 0, 2], (4, 'maj7'): [0, 2, 1, 1, 0, 0],
    (2, 'maj7'): [N, N, 0, 2, 2, 2], (5, 'maj7'): [N, N, 3, 2, 1, 0],
    (9, 'm7'):  [N, 0, 2, 0, 1, 0], (4, 'm7'):  [0, 2, 0, 0, 0, 0],
    (2, 'm7'):  [N, N, 0, 2, 1, 1],
    (9, 'sus4'): [N, 0, 2, 2, 3, 0], (2, 'sus4'): [N, N, 0, 2, 3, 3],
    (4, 'sus4'): [0, 2, 2, 2, 0, 0],
    (0, 'add9'): [N, 3, 2, 0, 3, 0], (2, 'add9'): [N, N, 0, 2, 3, 0],
}

# サフィックス -> ギターフォームのクオリティキー（未対応はNone＝理論ボイシングへ）
QUALITY_MAP = {
    '': 'maj', 'maj': 'maj', 'M': 'maj',
    'm': 'm', 'min': 'm', '-': 'm',
    '7': '7',
    'maj7': 'maj7', 'M7': 'maj7',
    'm7': 'm7', 'min7': 'm7',
    'm7b5': 'm7b5', 'ø': 'm7b5', 'm7-5': 'm7b5',
    'sus4': 'sus4', 'sus': 'sus4',
    '7sus4': '7sus4',
    'add9': 'add9', 'madd9': 'madd9',
    '6': '6', 'm6': 'm6', 'sus2': 'sus2',
}


def suffix_of(symbol: str) -> str:
    sym = symbol.strip().replace('♭', 'b').replace('♯', '#')
    m = re.match(r'^[A-Ga-g][#b]*(.*)$', sym)
    return m.group(1) if m else ''


def select_grip(root_pc: int, quality: str, position: str):
    """
    ルート/クオリティ/ポジションから、実際のギターの押さえ方
    （[6弦..1弦]の絶対フレット、Nはミュート）を選ぶ。対応形が無ければ None。
    """
    root_pc %= 12

    # Low: まずオープンコードを優先
    if position == 'Low' and (root_pc, quality) in OPEN_CHORDS:
        return list(OPEN_CHORDS[(root_pc, quality)])

    shapes = SHAPES.get(quality)
    if not shapes:
        return None

    # 各ルート弦でのバレー位置候補（2オクターブ分）
    cands = []  # (barre_fret, root_string, template)
    if shapes.get(6) is not None:
        f = (root_pc - OPEN_PC[0]) % 12
        cands += [(f, 6, shapes[6]), (f + 12, 6, shapes[6])]
    if shapes.get(5) is not None:
        f = (root_pc - OPEN_PC[1]) % 12
        cands += [(f, 5, shapes[5]), (f + 12, 5, shapes[5])]
    cands = [c for c in cands if 0 <= c[0] <= 16]
    if not cands:
        return None

    if position == 'Low':
        # 最も低いフレット（同フレットなら6弦ルート優先）
        cands.sort(key=lambda c: (c[0], 0 if c[1] == 6 else 1))
        pick = cands[0]
    elif position == 'Mid':
        # 5フレット付近。5弦ルート(A/Amフォーム)を優先
        r5 = [c for c in cands if c[1] == 5 and 2 <= c[0] <= 9]
        r6 = [c for c in cands if c[1] == 6 and 2 <= c[0] <= 9]
        pool = r5 or r6 or cands
        pool.sort(key=lambda c: abs(c[0] - 5))
        pick = pool[0]
    else:  # High
        # 8フレット以上。6弦ルート(E/Emフォーム)を優先
        r6 = [c for c in cands if c[1] == 6 and 7 <= c[0] <= 15]
        r5 = [c for c in cands if c[1] == 5 and 7 <= c[0] <= 15]
        pool = r6 or r5 or cands
        pool.sort(key=lambda c: abs(c[0] - 10))
        pick = pool[0]

    barre, _rs, tpl = pick
    return [(barre + off) if off is not None else None for off in tpl]


def grip_to_notes(frets):
    """[6弦..1弦]の絶対フレット列 -> MIDIノート(昇順)。"""
    notes = []
    for i, f in enumerate(frets):
        if f is None:
            continue
        notes.append(STRINGS[i] + f)
    return sorted(set(notes))


def interval_voicing(root_pc: int, intervals, position: str):
    """ギターフォーム未対応コード用の理論ベースのフォールバック・ボイシング。"""
    root_low = 40 + ((root_pc - OPEN_PC[0]) % 12)  # 40..51（低音弦域）
    if position == 'High':
        root_low += 12
    notes = [root_low + iv for iv in intervals] + [root_low - 12]  # ダブルルート
    return sorted(set(notes))


# ブラッシング（カッティングの「チャッ」という消音）用の弦群＝全開放弦をミュート
DEFAULT_MUTE_NOTES = list(STRINGS)


def is_brush(symbol) -> bool:
    """ブラッシング(消音ストローク)を表すトークンか。"""
    return str(symbol).strip().lower() in {'x', '×'}


def split_slash(symbol: str):
    """'C/E' -> ('C', 'E')、スラッシュ無しは (symbol, None)。"""
    s = symbol.strip()
    if '/' in s:
        a, _, b = s.partition('/')
        return a.strip(), b.strip()
    return s, None


def bass_note_midi(bass_pc: int):
    """指定ベース音を、低音弦（6弦E優先→5弦A）でできるだけ低く鳴らすMIDIノート。"""
    c6 = STRINGS[0] + ((bass_pc - OPEN_PC[0]) % 12)  # 6弦上（40..51）
    c5 = STRINGS[1] + ((bass_pc - OPEN_PC[1]) % 12)  # 5弦上（45..56）
    return min(c6, c5)


def chord_is_known(symbol: str) -> bool:
    """コード（分数コード含む）が解釈可能かどうか。"""
    if is_brush(symbol):
        return True  # ブラッシングは意図的な要素
    chord_part, bass = split_slash(symbol)
    ok = parse_chord(chord_part) is not None and parse_chord(chord_part)[3]
    if bass:
        b = bass.replace('♭', 'b').replace('♯', '#')
        ok = ok and re.match(r'^[A-Ga-g][#b]?$', b) is not None
    return bool(ok)


def get_chord_notes(symbol: str, position: str):
    """
    コード記号（分数コード対応）＋ポジションから、鳴らすMIDIノート列（昇順）を返す。
    分数コード（C/E 等）は、スラッシュ右側の音を最低音（ベース）に強制する。
    """
    chord_part, bass = split_slash(symbol)
    parsed = parse_chord(chord_part)
    if parsed is None:
        return []
    root_pc, intervals, _norm, _ok = parsed

    notes = None
    quality = QUALITY_MAP.get(suffix_of(chord_part))
    if quality is not None:
        grip = select_grip(root_pc, quality, position)
        if grip:
            g = grip_to_notes(grip)
            if g:
                notes = g
    if notes is None:
        notes = interval_voicing(root_pc, intervals, position)

    # --- 分数コード: 指定ベース音を最低音に差し替え ---
    if bass:
        bp = parse_chord(bass)
        if bp is not None:
            bmidi = bass_note_midi(bp[0])
            notes = [bmidi] + [n for n in set(notes) if n > bmidi]

    return sorted(set(notes))


def grip_text(symbol: str, position: str):
    """押さえ方を [×,3,5,5,5,3] 形式の文字列で返す（フォーム不明ならNone）。"""
    chord_part, bass = split_slash(symbol)
    parsed = parse_chord(chord_part)
    if parsed is None:
        return None
    quality = QUALITY_MAP.get(suffix_of(chord_part))
    if quality is None:
        return None
    grip = select_grip(parsed[0], quality, position)
    if not grip:
        return None
    txt = '[' + ', '.join('×' if f is None else str(f) for f in grip) + ']'
    if bass:
        txt += f'  (bass={bass})'
    return txt


# ---------------------------------------------------------------------------
# コード一覧の生成
# ---------------------------------------------------------------------------
def build_chord_sets(root_pc: int, is_minor: bool, use_seventh: bool):
    """
    各カテゴリのコードを生成。
    返り値: dict[str, list[(degree_label, root_name, suffix)]]
    """
    uf = use_flats_for(root_pc, is_minor)
    scale = NAT_MINOR_SCALE if is_minor else MAJOR_SCALE
    degrees = MINOR_DEGREES if is_minor else MAJOR_DEGREES
    quals = (MINOR_7TH_QUAL if use_seventh else MINOR_TRIAD_QUAL) if is_minor \
        else (MAJOR_7TH_QUAL if use_seventh else MAJOR_TRIAD_QUAL)

    sets = {}

    # --- ダイアトニックコード ---
    diatonic = []
    degree_roots = []
    for i, step in enumerate(scale):
        pc = (root_pc + step) % 12
        degree_roots.append(pc)
        diatonic.append((degrees[i], spell(pc, uf), quals[i]))
    sets['diatonic'] = diatonic

    # --- セカンダリードミナント (各ダイアトニックへ向かうV7) ---
    secondary = []
    if is_minor:
        target_idx = [2, 3, 4, 5, 6]  # bIII, iv, v, bVI, bVII へ
    else:
        target_idx = [1, 2, 3, 4, 5]  # ii, iii, IV, V, vi へ
    for idx in target_idx:
        target_pc = degree_roots[idx]
        dom_pc = (target_pc + 7) % 12  # 完全5度上 = そのコードのドミナント
        label = f'V7/{degrees[idx]}'
        secondary.append((label, spell(dom_pc, uf), '7'))
    sets['secondary'] = secondary

    # --- 借用コード ---
    borrowed = []
    if not is_minor:
        # 同主短調からの借用（J-POP頻出）
        borrowed.append(('iv (m7)',  spell((root_pc + 5) % 12, uf), 'm7'))
        borrowed.append(('♭VI maj7', spell((root_pc + 8) % 12, True), 'maj7'))
        borrowed.append(('♭VII 7',   spell((root_pc + 10) % 12, True), '7'))
        borrowed.append(('♭III maj7',spell((root_pc + 3) % 12, True), 'maj7'))
        borrowed.append(('iiø',      spell((root_pc + 2) % 12, uf), 'm7b5'))
        borrowed.append(('iv',       spell((root_pc + 5) % 12, uf), 'm'))
    else:
        # 同主長調からの借用 + 和声的短音階のドミナント
        borrowed.append(('V7',        spell((root_pc + 7) % 12, uf), '7'))
        borrowed.append(('IV (major)',spell((root_pc + 5) % 12, uf), ''))
        borrowed.append(('II7',       spell((root_pc + 2) % 12, uf), '7'))
        borrowed.append(('♭II maj7',  spell((root_pc + 1) % 12, True), 'maj7'))
        borrowed.append(('IVmaj7',    spell((root_pc + 5) % 12, uf), 'maj7'))
    sets['borrowed'] = borrowed

    # --- 裏コード (トライトーン・サブスティチューション) ---
    tritone = []
    # V7 の代理 = 半音上のドミナント (subV/I = ♭II7)
    subs = [('subV/I', 0), ('subV/ii', 1), ('subV/V', 4), ('subV/vi', 5)] if not is_minor \
        else [('subV/i', 0), ('subV/iv', 3), ('subV/V', 4), ('subV/♭VI', 5)]
    for label, idx in subs:
        target_pc = degree_roots[idx]
        sub_pc = (target_pc + 1) % 12  # ターゲットの半音上のドミナント
        tritone.append((label, spell(sub_pc, True), '7'))
    sets['tritone'] = tritone

    return sets


# ---------------------------------------------------------------------------
# 定番コード進行（キーに合わせて自動生成）
# ---------------------------------------------------------------------------
# (ラベル, 1コードあたりの拍数, [(メジャートニックからの半音, クオリティ), ...])
# メジャー長音階の度数→半音: I=0, II=2, III=4, IV=5, V=7, VI=9, VII=11
FAMOUS_PROGRESSIONS = {
    '👑 王道進行': ('IV→V→III7→VIm', 4.0,
                  [(5, ''), (7, ''), (4, '7'), (9, 'm')]),
    '🌃 小室進行': ('VIm→IV→V→I', 4.0,
                  [(9, 'm'), (5, ''), (7, ''), (0, '')]),
    '🍷 丸サ進行': ('IVM7→III7→VIm7→I7', 4.0,
                  [(5, 'maj7'), (4, '7'), (9, 'm7'), (0, '7')]),
    '🎼 カノン進行': ('I→V→VIm→IIIm→IV→I→IV→V', 2.0,
                  [(0, ''), (7, ''), (9, 'm'), (4, 'm'),
                   (5, ''), (0, ''), (5, ''), (7, '')]),
}


def build_progression(name, root_pc, is_minor):
    """選択中のキーに合わせて、定番進行を (symbol, beats) のリストに展開する。"""
    _desc, beats, degrees = FAMOUS_PROGRESSIONS[name]
    # マイナー選択時は平行長調（短3度上）をトニックとして展開（VImが選択した短調主和音に一致）
    tonic = (root_pc + 3) % 12 if is_minor else root_pc % 12
    uf = use_flats_for(tonic, False)
    items = []
    for off, suf in degrees:
        name_ = spell((tonic + off) % 12, uf)
        items.append((f'{name_}{suf}', beats))
    return items


# ---------------------------------------------------------------------------
# ストラム（ズレ幅・ストローク方向）のリアル化
# ---------------------------------------------------------------------------
def strum_ms_range(beats):
    """音符が短いほどストラムのズレ幅(ms)をシャープに。"""
    if beats >= 2.0:      # 全音符・2分音符: ゆったりジャラン
        return (25, 30)
    if beats >= 1.0:      # 4分・付点4分: 中庸
        return (15, 20)
    return (8, 12)        # 8分・16分・付点8分: カッティング用の素早いストラム


def order_notes(notes, direction):
    """ダウン=低音弦→高音弦、アップ=高音弦→低音弦 の発音順に並べる。"""
    asc = sorted(notes)
    return asc if direction == 'down' else list(reversed(asc))


def stroke_directions(items):
    """
    各コードのストローク方向(down/up)を決定。
    - 基本はダウン
    - 細かい音符(8分以下)が連続、または同じコードを連続した場合はオルタネイト(交互)
    """
    dirs = []
    prev_sym = None
    prev_fine = False
    prev_brush = False
    last_dir = 'down'
    for sym, beats in items:
        fine = beats <= 0.5
        brush = is_brush(sym)
        same = (prev_sym is not None and sym == prev_sym)
        # 細かい音符の連続 / 同じコードの連続 / ブラッシング絡みはオルタネイト
        if same or (fine and prev_fine) or brush or prev_brush:
            direction = 'up' if last_dir == 'down' else 'down'
        else:
            direction = 'down'
        dirs.append(direction)
        last_dir = direction
        prev_sym = sym
        prev_fine = fine
        prev_brush = brush
    return dirs


# ---------------------------------------------------------------------------
# MIDI 生成（ギターらしいボイシング）
# ---------------------------------------------------------------------------
def build_midi(items, bpm=120, position='Mid'):
    """
    コード進行をMIDI化。items は (symbol, beats) のリスト。
    - 長さ: コードごとの拍数だけ鳴らして次へ（デルタタイムを正確に計算）
    - ボイシング: 選択ポジションのギターの実際の押さえ方（分数コード対応）
    - ストラム: 音符が短いほどズレ幅をシャープに。ダウン／アップを自動で交互に
    - ゆらぎ: ベロシティを100前後でランダムに
    """
    TPB = 480
    ticks_per_ms = TPB * bpm / 60000.0

    mid = MidiFile(ticks_per_beat=TPB)
    track = MidiTrack()
    mid.tracks.append(track)
    track.append(MetaMessage('set_tempo', tempo=bpm2tempo(bpm), time=0))
    track.append(MetaMessage('track_name', name='Guitar Chord Helper', time=0))
    track.append(Message('program_change', program=27, time=0))  # 27: Electric Guitar (clean)

    events = []  # (abs_tick, order, type, note, velocity)
    skipped = []
    directions = stroke_directions(items)  # 各コードのダウン/アップ

    cursor = 0          # 現在の絶対tick位置
    last_notes = None   # 直前のコードの運指（ブラッシング用に保持）
    for (symbol, beats), direction in zip(items, directions):
        dur = max(1, int(round(beats * TPB)))  # この音符の長さ(tick)
        if not chord_is_known(symbol):
            skipped.append(symbol)

        brush = is_brush(symbol)
        if brush:
            # ブラッシング: 直前のコードの運指を維持（無ければ全開放弦ミュート）
            notes = sorted(last_notes) if last_notes else sorted(DEFAULT_MUTE_NOTES)
        else:
            # 実際のギターの運指から弦ごとのMIDIノートを取得
            notes = sorted(get_chord_notes(symbol, position))
            if notes:
                last_notes = notes

        if not notes:
            cursor += dur
            continue

        # ストローク方向に応じた発音順（down=低→高 / up=高→低）と、音符長に応じたズレ幅
        order = order_notes(notes, direction)
        lo, hi = strum_ms_range(beats)
        start = cursor

        if brush:
            # 「チャッ」: 発音時間を極端に短く(約40ms)、ベロシティ高め
            sound = max(1, int(round(40 * ticks_per_ms)))
            cum = 0
            for i, note in enumerate(order):
                if i > 0:
                    cum += int(round(random.randint(lo, hi) * ticks_per_ms))
                on_tick = start + cum
                off_tick = on_tick + sound
                vel = max(1, min(127, int(random.gauss(112, 6))))  # アタック強め
                events.append((on_tick, 1, 'on', note, vel))
                events.append((off_tick, 0, 'off', note, 0))
        else:
            gap = min(12, max(1, dur // 8))  # 次の音符との間に僅かな隙間
            cum = 0
            for i, note in enumerate(order):
                if i > 0:
                    # 音符長に応じたストラムのズレ幅を累積
                    cum += int(round(random.randint(lo, hi) * ticks_per_ms))
                on_tick = min(start + cum, start + dur - 2)  # 音符内に収める
                off_tick = max(on_tick + 1, start + dur - gap)
                vel = max(1, min(127, int(random.gauss(100, 6))))  # 100前後のゆらぎ
                events.append((on_tick, 1, 'on', note, vel))
                events.append((off_tick, 0, 'off', note, 0))
        cursor += dur

    # 絶対時刻でソートして delta time に変換（同時刻は note_off を先に）
    events.sort(key=lambda e: (e[0], e[1]))
    last = 0
    for abs_tick, _order, etype, note, vel in events:
        delta = abs_tick - last
        last = abs_tick
        if etype == 'on':
            track.append(Message('note_on', note=note, velocity=vel, time=delta))
        else:
            track.append(Message('note_off', note=note, velocity=0, time=delta))

    buf = io.BytesIO()
    mid.save(file=buf)
    return buf.getvalue(), skipped


# ---------------------------------------------------------------------------
# 音声プレビュー（ブラウザ再生用のWAVをその場で合成）
# ---------------------------------------------------------------------------
def synth_chord_wav(symbol, position='Mid', beats=4.0, bpm=120, sr=22050,
                    brush=False, direction='down'):
    """
    コードの構成音から「ジャカジャーン」と鳴るWAVバイト列を合成。
    - get_chord_notes で、選択ポジションのギターの実際の押さえ方（分数コード対応）を取得
    - 音符の長さ(beats)に応じて鳴る時間とストラムのズレ幅を調整
    - ストローク方向(down=低→高 / up=高→低)で発音順を反転
    - brush=True: 「チャッ」というパーカッシブな消音音（短い減衰＋ノイズ）
    """
    midis = get_chord_notes(symbol, position)
    if not midis and brush:
        midis = list(DEFAULT_MUTE_NOTES)  # 直前コードが無いブラッシングは開放弦ミュート
    if not midis:
        return None

    # 発音順（方向）と、音符長に応じたズレ幅（ms→秒の中央値）
    midis = order_notes(midis, direction)
    lo, hi = strum_ms_range(beats)
    strum = (lo + hi) / 2.0 / 1000.0

    if brush:
        # 短いパーカッシブ音（チャッ）
        dur = 0.22
        n = int(sr * dur)
        audio = np.zeros(n, dtype=np.float32)
        for i, m in enumerate(midis):
            freq = 440.0 * 2 ** ((m - 69) / 12.0)
            d = int(i * strum * sr)
            if d >= n:
                break
            tt = np.arange(n - d) / sr
            env = np.exp(-45.0 * tt)  # 一瞬で減衰
            tone = np.sin(2 * np.pi * freq * tt)
            audio[d:] += (tone * env) / len(midis)
        # ピックが弦を擦るアタックノイズを重ねて「チャッ」を強調
        tt = np.arange(n) / sr
        noise = (np.random.rand(n).astype(np.float32) * 2 - 1) * np.exp(-60.0 * tt)
        audio += noise * 0.5
        fade = min(int(0.01 * sr), n)
        if fade > 0:
            audio[-fade:] *= np.linspace(1.0, 0.0, fade)
        peak = float(np.max(np.abs(audio))) or 1.0
        pcm = np.clip(audio / peak * 0.9, -1.0, 1.0)
        pcm = (pcm * 32767).astype('<i2')
        buf = io.BytesIO()
        with wave.open(buf, 'wb') as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(sr)
            w.writeframes(pcm.tobytes())
        return buf.getvalue()

    # 拍数→秒（試聴しやすいよう下限/上限でクランプ）
    dur = min(3.0, max(0.6, beats * 60.0 / bpm + 0.35))

    n = int(sr * dur)
    audio = np.zeros(n, dtype=np.float32)

    for i, m in enumerate(midis):
        freq = 440.0 * 2 ** ((m - 69) / 12.0)
        d = int(i * strum * sr)
        if d >= n:
            break
        tt = np.arange(n - d) / sr
        env = np.exp(-3.2 * tt)                         # 撥弦の減衰
        tone = np.sin(2 * np.pi * freq * tt) \
            + 0.25 * np.sin(2 * np.pi * 2 * freq * tt)  # 軽い倍音で芯を足す
        audio[d:] += (tone * env) / len(midis)

    # 末尾の小さなフェードでプチノイズを防止
    fade = min(int(0.02 * sr), n)
    if fade > 0:
        audio[-fade:] *= np.linspace(1.0, 0.0, fade)

    peak = float(np.max(np.abs(audio))) or 1.0
    pcm = np.clip(audio / peak * 0.9, -1.0, 1.0)
    pcm = (pcm * 32767).astype('<i2')

    buf = io.BytesIO()
    with wave.open(buf, 'wb') as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(pcm.tobytes())
    return buf.getvalue()


# ---------------------------------------------------------------------------
# Streamlit UI
# ---------------------------------------------------------------------------
st.set_page_config(page_title='Guitar Chord Helper', page_icon='🎸', layout='wide')

st.markdown("""
<style>
.stButton > button { width: 100%; font-weight: 600; }
div[data-testid="stHorizontalBlock"] { gap: 0.4rem; }
.prog-chip {
    display:inline-block; padding:6px 12px; margin:3px;
    background:#2b2f3a; color:#fafafa; border-radius:8px;
    font-family: monospace; font-size:1.05rem; border:1px solid #444;
}
/* プレビュー用のオーディオプレイヤーは画面を汚さないよう非表示にする */
#chord-preview-audio + div [data-testid="stAudio"],
#chord-preview-audio ~ div [data-testid="stAudio"] {
    height: 0 !important; min-height: 0 !important;
    margin: 0 !important; padding: 0 !important; overflow: hidden;
}
</style>
""", unsafe_allow_html=True)

st.title('🎸 Guitar Chord Helper')
st.caption('キーとポジションを選んでコードをポチポチ → 実際のギター運指のボイシングで試聴＆MIDI書き出し')

if 'progression' not in st.session_state:
    st.session_state.progression = []   # [(symbol, beats), ...]
if 'preview_symbol' not in st.session_state:
    st.session_state.preview_symbol = None
if 'preview_beats' not in st.session_state:
    st.session_state.preview_beats = 4.0
if 'preview_brush' not in st.session_state:
    st.session_state.preview_brush = False
if 'preview_dir' not in st.session_state:
    st.session_state.preview_dir = 'down'

# --- リズム（音符の長さ）の定義 ---
NOTE_LENGTHS = {
    '1小節（全音符）': 4.0,
    '2拍（2分音符）': 2.0,
    '付点4分音符（1.5拍）': 1.5,
    '1拍（4分音符）': 1.0,
    '付点8分音符（0.75拍）': 0.75,
    '0.5拍（8分音符）': 0.5,
    '0.25拍（16分音符）': 0.25,
}
BEAT_LABEL = {
    4.0: '1小節', 2.0: '2拍', 1.5: '付点4分', 1.0: '1拍',
    0.75: '付点8分', 0.5: '½拍', 0.25: '16分',
}


def beats_label(b):
    return BEAT_LABEL.get(float(b), f'{b:g}拍')


def norm_items(raw, default_beats=4.0):
    """進行データを (symbol, beats) のタプルに正規化（旧形式の文字列にも対応）。"""
    out = []
    for it in raw:
        if isinstance(it, (tuple, list)) and len(it) == 2:
            out.append((str(it[0]), float(it[1])))
        else:
            out.append((str(it), default_beats))
    return out


def fmt_prog_text(items):
    """[(C,1.0),(G,0.5)] -> 'C@1 G@0.5'。"""
    return ' '.join(f'{s}@{b:g}' for s, b in items)


def parse_prog_text(text, default_beats):
    """'C@1 G@0.5 Am' を [(symbol, beats)] に。@省略時は default_beats。"""
    items = []
    for tok in text.split():
        sym, beats = tok, default_beats
        if '@' in tok:
            s, _, b = tok.rpartition('@')
            try:
                beats = float(b)
                sym = s
            except ValueError:
                sym = tok
        if sym:
            items.append((sym, beats))
    return items

# --- サイドバー（キー設定） ---
with st.sidebar:
    st.header('🎼 キー設定')
    key_label = st.selectbox('キー (Root)', [k[0] for k in KEY_OPTIONS], index=0)
    root_pc = dict(KEY_OPTIONS)[key_label]
    mode = st.radio('スケール', ['メジャー', 'マイナー'], horizontal=True)
    is_minor = (mode == 'マイナー')
    seventh_mode = st.radio('ダイアトニックの基本形', ['トライアド (3和音)', '7th (4和音)'], index=1)
    use_seventh = seventh_mode.startswith('7th')

    st.divider()
    st.header('🎸 演奏ポジション')
    POSITION_LABELS = {
        'Low':  'ローコード / 開放弦フォーム (Low)',
        'Mid':  '5フレット付近 / A・Dmフォーム (Mid)',
        'High': '8フレット以上 / E・Amフォーム (High)',
    }
    position = st.radio(
        'コードフォーム',
        ['Low', 'Mid', 'High'],
        format_func=lambda p: POSITION_LABELS[p],
        index=0,
    )

    st.divider()
    st.header('🎚 出力設定')
    bpm = st.slider('テンポ (BPM)', 40, 200, 120, 5)

    st.divider()
    st.caption('💡 装飾を選んでからコードボタンを押すと、その装飾が適用されて進行に追加されます。')

# --- 装飾セレクタ ＆ リズム（音符の長さ）セレクタ ---
dcol, rcol = st.columns([3, 2])
with dcol:
    st.subheader('🎛 装飾（バリエーション）')
    deco = st.radio(
        '選んだ状態でコードを押すと反映されます',
        ['Base', '7th', 'sus4', 'add9'],
        horizontal=True,
        label_visibility='collapsed',
    )
    deco_help = {
        'Base': 'そのままのコード',
        '7th':  'セブンスを付加（I→maj7, ii→m7, V→7 …）',
        'sus4': '3度を4度に（〜sus4 / 7sus4）',
        'add9': '9度を追加（〜add9）',
    }
    st.caption(f'現在の装飾: **{deco}** — {deco_help[deco]}')
with rcol:
    st.subheader('🥁 音符の長さ（リズム）')
    LENGTH_OPTIONS = list(NOTE_LENGTHS.keys()) + ['ブラッシング（x）']
    length_label = st.selectbox(
        'note length', LENGTH_OPTIONS, index=0, label_visibility='collapsed',
    )
    is_brush_mode = (length_label == 'ブラッシング（x）')
    note_beats = 0.5 if is_brush_mode else NOTE_LENGTHS[length_label]
    if is_brush_mode:
        st.caption('コードを押すと「チャッ」という消音（×）を追加。直前のコードの運指を活かしたカッティングになります。')
    else:
        st.caption(f'クリックすると **{length_label}** の長さで追加されます。同じコードを連打すれば、その長さで刻めます。')

# --- 定番コード進行を読み込む ---
st.subheader('🚀 定番コード進行を読み込む')
st.caption(f'現在のキー（**{key_label} {mode}**）に合わせて自動変換し、進行を一発で展開（上書き）します。読み込み後すぐにMIDI生成できます。')
pcols = st.columns(len(FAMOUS_PROGRESSIONS))
for (pname, (pdesc, pbeats, pdeg)), pcol in zip(FAMOUS_PROGRESSIONS.items(), pcols):
    with pcol:
        if st.button(pname, key=f'famous_{pname}', use_container_width=True, help=pdesc):
            st.session_state.progression = build_progression(pname, root_pc, is_minor)
            st.session_state.preview_symbol = None
            st.rerun()
        st.markdown(
            f"<div style='text-align:center;font-size:0.7rem;color:#888;margin-top:-4px'>{pdesc}</div>",
            unsafe_allow_html=True,
        )

st.write('')

# --- コードボタン群 ---
chord_sets = build_chord_sets(root_pc, is_minor, use_seventh)

SECTION_META = [
    ('diatonic',  '🟢 ダイアトニックコード', '調の中心となる基本コード'),
    ('secondary', '🟡 セカンダリードミナント', '各コードへ向かう推進力のあるドミナント7th'),
    ('borrowed',  '🔵 借用コード', 'J-POPで多用される切ない響き（同主調から借用）'),
    ('tritone',   '🟣 裏コード', 'V7の代わりに使える半音上のドミナント代理'),
]


def prev_real_symbol():
    """進行リストの末尾から、ブラッシングでない直前のコードを探す。"""
    for s, _b in reversed(st.session_state.progression):
        if not is_brush(s):
            return s
    return None


def click_direction(sym, fine):
    """連続クリック時にダウン↔アップを交互に切り替えてプレビューに反映。"""
    prev_sym = st.session_state.get('prev_click_sym')
    prev_fine = st.session_state.get('prev_click_fine', False)
    prev_brush = st.session_state.get('prev_click_brush', False)
    last_dir = st.session_state.get('preview_dir', 'down')
    brush = is_brush(sym)
    same = (prev_sym is not None and sym == prev_sym)
    if same or (fine and prev_fine) or brush or prev_brush:
        d = 'up' if last_dir == 'down' else 'down'
    else:
        d = 'down'
    st.session_state.preview_dir = d
    st.session_state.prev_click_sym = sym
    st.session_state.prev_click_fine = fine
    st.session_state.prev_click_brush = brush
    return d


def add_brush():
    """ブラッシング(×)を追加し、直前コードのプレビューを設定。"""
    prev = prev_real_symbol()
    st.session_state.progression.append(('x', 0.5))
    st.session_state.preview_symbol = prev if prev else 'x'
    st.session_state.preview_beats = 0.5
    st.session_state.preview_brush = True
    click_direction('x', True)


def render_section(key, title, desc):
    chords = chord_sets[key]
    st.markdown(f'#### {title}')
    st.caption(desc)
    cols = st.columns(len(chords))
    for i, (label, root_name, suffix) in enumerate(chords):
        final_suffix = decorate(suffix, deco)
        symbol = f'{root_name}{final_suffix}'
        with cols[i]:
            if st.button(symbol, key=f'{key}_{i}', help=f'度数: {label}'):
                if is_brush_mode:
                    # ブラッシングモード: 消音(×)として登録（直前コードの運指を維持）
                    add_brush()
                else:
                    # 選択中の音符の長さ(beats)も一緒に保存
                    st.session_state.progression.append((symbol, note_beats))
                    st.session_state.preview_symbol = symbol  # クリックで音声プレビュー
                    st.session_state.preview_beats = note_beats
                    st.session_state.preview_brush = False
                    click_direction(symbol, note_beats <= 0.5)
        st.markdown(
            f"<div style='text-align:center;font-size:0.72rem;color:#888;margin-top:-6px'>{label}</div>",
            unsafe_allow_html=True,
        )


for key, title, desc in SECTION_META:
    render_section(key, title, desc)
    st.write('')

# --- 音声プレビュー（直前に押したコードを自動再生） ---
if st.session_state.preview_symbol:
    sym = st.session_state.preview_symbol
    pbeats = st.session_state.get('preview_beats', 4.0)
    pbrush = st.session_state.get('preview_brush', False)
    pdir = st.session_state.get('preview_dir', 'down')
    arrow = '↓ ダウン' if pdir == 'down' else '↑ アップ'
    if pbrush:
        base = '直前のコードを消音' if not is_brush(sym) else '開放弦ミュート'
        st.caption(f'🔊 プレビュー中: 🤚 **ブラッシング（×）** ／ {base}（チャッ） ／ {arrow}')
    else:
        gt = grip_text(sym, position)
        pos_note = f'　運指[6→1弦]: {gt}' if gt else '　（テンション系フォーム）'
        st.caption(f'🔊 プレビュー中: **{sym}** ［{beats_label(pbeats)}・{arrow}］ ／ {POSITION_LABELS[position]}{pos_note}')
    st.markdown("<div id='chord-preview-audio'></div>", unsafe_allow_html=True)
    wav = synth_chord_wav(sym, position, beats=pbeats, bpm=bpm, brush=pbrush, direction=pdir)
    if wav:
        st.audio(wav, format='audio/wav', autoplay=True)

st.divider()

# --- コード進行パネル ---
st.subheader('📝 コード進行')

prog = norm_items(st.session_state.progression)
st.session_state.progression = prog  # 正規化を反映
if prog:
    parts = []
    for s, b in prog:
        if is_brush(s):
            parts.append(
                f"<span class='prog-chip' style='background:#3a2b2b;border-color:#6b4a4a'>🤚 ×"
                f"<span style='font-size:0.72rem;color:#caa;margin-left:6px'>{beats_label(b)}</span></span>"
            )
        else:
            parts.append(
                f"<span class='prog-chip'>{s}"
                f"<span style='font-size:0.72rem;color:#9aa;margin-left:6px'>{beats_label(b)}</span></span>"
            )
    st.markdown(''.join(parts), unsafe_allow_html=True)
    total_beats = sum(b for _, b in prog)
    st.caption(f'合計 {len(prog)} コード ／ {total_beats:g} 拍（約 {total_beats / 4:g} 小節）')
else:
    st.info('上のボタンを押すか、下のテキスト欄に入力してコード進行を作りましょう。')

c1, c2, c3, c4 = st.columns([1, 1, 1.4, 3])
with c1:
    if st.button('↩ 一つ戻す', disabled=not prog):
        if prog:
            prog.pop()
            st.session_state.preview_symbol = None
            st.rerun()
with c2:
    if st.button('🗑 クリア', disabled=not prog):
        st.session_state.progression = []
        st.session_state.preview_symbol = None
        st.rerun()
with c3:
    if st.button('🤚 ブラッシング(×)', help='直前のコードを消音した「チャッ」を1つ追加'):
        add_brush()
        st.rerun()

# --- 手動テキスト入力 ---
st.markdown(
    '**テキストで微調整**（スペース区切り）　'
    '・分数コード: `C/E` `Am7/G`　'
    '・長さ指定: `コード@拍数`（例: `C@1 G@0.5 Am@2`）。`@`省略時は上で選んだ長さ。'
)
tcol1, tcol2 = st.columns([5, 1])
with tcol1:
    text_value = st.text_input(
        'progression text',
        value=fmt_prog_text(prog),
        label_visibility='collapsed',
    )
with tcol2:
    if st.button('反映', use_container_width=True):
        st.session_state.progression = parse_prog_text(text_value, note_beats)
        st.session_state.preview_symbol = None
        st.rerun()

st.divider()

# --- MIDI生成 / ダウンロード ---
st.subheader('🎹 MIDI生成 & ダウンロード')

gcol1, gcol2 = st.columns([1, 3])
with gcol1:
    generate = st.button('🎸 MIDI生成', type='primary', disabled=not prog, use_container_width=True)

if generate and prog:
    midi_bytes, skipped = build_midi(prog, bpm=bpm, position=position)
    st.session_state.midi_bytes = midi_bytes
    st.session_state.midi_skipped = skipped
    st.session_state.midi_prog = list(prog)
    st.session_state.preview_symbol = None

if st.session_state.get('midi_bytes'):
    skipped = st.session_state.get('midi_skipped', [])
    if skipped:
        st.warning('解釈できなかったコードは長三和音として処理しました: ' + ', '.join(sorted(set(skipped))))
    mprog = st.session_state.get('midi_prog', [])
    mbeats = sum(b for _, b in mprog) if mprog else 0
    st.success(f'生成完了！ {len(mprog)} コード ／ {mbeats:g} 拍（約 {mbeats / 4:g} 小節）／ {bpm} BPM')
    st.download_button(
        label='⬇ chord_progression.mid をダウンロード',
        data=st.session_state.midi_bytes,
        file_name='chord_progression.mid',
        mime='audio/midi',
        type='primary',
    )

st.caption('ボイシング: 選択ポジションの実際のギター運指（弦×フレット・分数コード対応）＋指定リズム（音符の長さ）＋ストラム（低音弦→高音弦へ20〜30msの時間差）＋ベロシティのゆらぎで、リアルな演奏を生成します。')
