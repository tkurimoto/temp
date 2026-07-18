import os, sys
import hid

# python lighting.py active    → 白ベース＋オレンジ帯が左→右（Claude作業中）
# python lighting.py waiting   → オレンジの速い脈動（許可待ち）
# python lighting.py idle      → Vialで設定した本来の光り方に復帰
# --force を付けると重複送信抑止を無視して必ず送る

VENDOR_ID  = 0x03A8  # OLKB
PRODUCT_ID = 0xA4F9  # Planck rev6_drop
USAGE_PAGE = 0xFF60  # QMK raw HID
USAGE      = 0x61

# 独自プロトコル（ファームのraw_hid_receive_kb）: idleのEEPROM復帰専用
CC_CMD, CC_OP_RESTORE, CC_ACK = 0xF0, 0x00, 0x5A

# VialRGBプロトコル（ファーム標準搭載）: エフェクト設定用
VIA_LIGHTING_SET_VALUE = 0x07
VIALRGB_SET_MODE       = 0x41

# VialRGB安定モードID（vialrgb_effects.inc、並び替え禁止のenum）。主要なもののみ列挙
VRGB_OFF, VRGB_SOLID, VRGB_BREATHING, VRGB_BAND_SAT, VRGB_BAND_VAL = 0, 2, 6, 7, 8
VRGB_CYCLE_ALL, VRGB_CYCLE_LEFT_RIGHT, VRGB_RAINBOW_CHEVRON = 13, 14, 16

# 状態→演出テーブル。追加・調整はここを編集するだけ（ファーム変更不要）
# SET時のパラメータ: (vialrgb_mode, hue, sat, val, speed)
STATES = {
    "idle":    None,                                # RESTORE（Vial設定に復帰）
    "active":  (VRGB_BAND_SAT, 21, 180, 80, 255),  # 白ベース＋オレンジ帯が左→右
    "waiting": (VRGB_BREATHING, 21, 255, 80, 120),  # オレンジの速い脈動（許可待ち）
}
#                     装飾色hue↑  彩度↑  ↑明るさ ↑速さ

STATE_FILE = os.path.join(os.environ.get("TEMP", "."), "cc_lighting_state.txt")


def open_raw_hid():
    # キーボード/マウス等の別インターフェースを掴まないよう usage_page で選別する
    for d in hid.enumerate(VENDOR_ID, PRODUCT_ID):
        if d["usage_page"] == USAGE_PAGE and d["usage"] == USAGE:
            dev = hid.device()
            dev.open_path(d["path"])
            return dev
    raise RuntimeError("raw HIDインターフェースが見つかりません（キーボード未接続？）")


def send(dev, payload, ack_check):
    pkt = [0x00] + payload
    pkt += [0x00] * (33 - len(pkt))  # Windowsはレポート長ぴったり必須
    dev.write(pkt)
    resp = dev.read(32, timeout_ms=300)
    return bool(resp) and ack_check(resp)


def apply_state(dev, state):
    spec = STATES[state]
    if spec is None:
        # 独自コマンド: ファームがACKマジックを返す
        return send(dev, [CC_CMD, CC_OP_RESTORE],
                    lambda r: r[0] == CC_CMD and r[-1] == CC_ACK)
    mode, hue, sat, val, speed = spec
    # VialRGB: [0x07, 0x41, mode_lo, mode_hi, speed, h, s, v]（エコーバックで確認）
    return send(dev, [VIA_LIGHTING_SET_VALUE, VIALRGB_SET_MODE,
                      mode & 0xFF, mode >> 8, speed, hue, sat, val],
                lambda r: r[0] == VIA_LIGHTING_SET_VALUE and r[1] == VIALRGB_SET_MODE)


def main():
    args = [a for a in sys.argv[1:] if a != "--force"]
    force = "--force" in sys.argv
    state = args[0] if args else "idle"
    if state not in STATES:
        sys.exit(f"不明な状態: {state}（{', '.join(STATES)} のいずれか）")

    # 高頻度フック（PostToolUse等）対策: 同一状態の再送はHIDを開かず終了
    if not force:
        try:
            with open(STATE_FILE, encoding="utf-8") as f:
                if f.read().strip() == state:
                    print("OK (skip)")
                    return
        except OSError:
            pass

    dev = open_raw_hid()
    try:
        ok = apply_state(dev, state)
    finally:
        dev.close()

    if ok:
        try:
            with open(STATE_FILE, "w", encoding="utf-8") as f:
                f.write(state)
        except OSError:
            pass
    print("OK" if ok else "NG: 応答不正（ファームウェア未対応の可能性）")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
