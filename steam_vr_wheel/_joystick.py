# -*- coding: utf-8 -*-
"""
steam_vr_wheel/_joystick.py ― SteamVR Virtual Cockpit: VR 操縦桿 + スロットル (vJoy 出力) と SACC 風 HUD

■ この説明は、後でこのファイルを触る人 / 他の LLM・チャット向け
  動作環境 (変えないこと):
    - Windows, ポータブル Python 3.5.3 64bit  → f文字列・型注釈・:=・数値の _ 区切り・*args の後ろのカンマは使えない。
      dict は順序が保証されないので、順序が大事な設定はリストにする。
    - pyopenvr 1.0.0701 (同梱の古い版)  → 新しい版と関数の引数が違うものがある (try/except TypeError で両対応している)。
        getDeviceToAbsoluteTrackingPose(universe, predict, count) / getComponentState(name, comp) など。
    - Pillow, glfw, PyOpenGL (HUD 用)。GPU は RTX 3060、ヘッドセットは Quest 3。
    - 呼び出し元: steam_vr_wheel/wheel.py が Joystick() を引数なしで作り、毎フレーム update(left_ctr, right_ctr)。
      self.device (vJoy), self.config は親クラス VirtualPad (_virtualpad.py) が用意する。継承順は変えないこと。
      0.1.19 から、Joystick は self.device を InputBus (出力のバス) で包む。vJoy へは必ず self.device の
      set_button / set_axis / set_cont_pov で出す (self.device._sdk を直接呼ぶと、バスを通らず OR も見張りも効かない)。
      0.1.21 から、コントローラーのボタン・トリガーは InputLayer を通る (生の入力 → 名前つきの入力 → 割り当て → 命令 → バス)。
      新しい入力の出し方は、命令 (InputLayer.COMMANDS) と割り当て (DEFAULT_INPUT_BINDINGS) に足す。生の値を vJoy へ直接書かないこと。
  設定:
    - ユーザーが変える変数には "# [CONFIG]" を付けてある (後で設定ファイルにまとめる予定)。新しい設定にも必ず付ける。
  詳しい説明 (コンソールのキー・版ごとの変更 (0.1.x)・構成・HUD の信号・座標・テスト) は docs/joystick_説明.md にある
  (2026-12-05 にこのファイルの先頭から移した。ファイルが大きくなりすぎたため。版を上げたら、そちらに変更を書き足す)。

"""
import os
import re
import json
import threading
import atexit
import math
import time
from collections import deque
from PIL import Image, ImageDraw, ImageFont
import openvr
try:
    import msvcrt          # Windows: コンソールのキー入力(Cキー)でピボット計測を起動
except ImportError:
    msvcrt = None

from steam_vr_wheel.pyvjoy.vjoydevice import (
    HID_USAGE_X, HID_USAGE_Y, HID_USAGE_Z,
    HID_USAGE_RX, HID_USAGE_RY, HID_USAGE_RZ,
    HID_USAGE_SL0, HID_USAGE_SL1             # 0.1.21: トリガーの軸 (InputLayer の 'vjoy_axis' が使う)
)
from steam_vr_wheel._virtualpad import VirtualPad, RightTrackpadAxisDisablerMixin, LeftTrackpadAxisDisablerMixin


# ==============================================================================
# HUD-SWAP: 解決済み。原因は軸の「呼び名」の取り違え (下の _stick_outputs を参照)。
# 計算側の名前を直したので、HUDの入れ替えは不要になった (既定 False)。
# ==============================================================================
HUD_SWAP_YAW_ROLL = False

# スティック(右コントローラー)の姿勢の扱い
JOY_LEGACY_SCALING = False          # [CONFIG] True: 旧計算(角度×sin(θ/2))に戻す。新旧の比較用
JOY_ALIGN_TO_GRAB_HEADING = True   # [CONFIG] つかんだ瞬間のコントローラーの向きに軸をそろえる (プレイエリアの向きに依存しない)

# ==============================================================================
# システム名とバージョン ― 起動時にコンソール (CMD) へ表示。HUD は起動時に中央へ大きく出して消し (HUD_SPLASH_*)、
#   小さなバージョン表記を通知の段 (Bマーク) の数段上 = HUD の右上の端に常に出す (HUD_VERSION_*)
#   変更を配るたびに APP_VERSION を上げる (他の LLM・チャットで作業したときも上げること)。
#   HUD は Hornet フォント (英数字のみ) で描くので、英数字と記号だけで書く。
# ==============================================================================
APP_NAME = 'SteamVR Virtual Cockpit'       # システム名 (steam-vr-wheel を元にした操縦桿 + スロットル + HUD)。
                                           #   SACC が設計の元。仮想の物理スイッチを押すような仕組みは (今のところ) 無い
APP_VERSION = '0.1.61'                     # このプログラムの版 (変更を配るたびに上げる)
APP_BASE_VERSION = '2.5.4a'                # 元にした steam-vr-wheel の版


def app_version_text():
    """'SteamVR Virtual Cockpit v0.1.0 (steam-vr-wheel 2.5.4a)' のような1行 (コンソール用)。"""
    return '{} v{} (steam-vr-wheel {})'.format(APP_NAME, APP_VERSION, APP_BASE_VERSION)


def app_version_short():
    """'V0.1.1' (HUD の右上の表記用。システム名は起動時の表示にだけ出す)。"""
    return 'V{}'.format(APP_VERSION)

# ==============================================================================
# [CONFIG] HUD ユーザー設定 ― ユーザーが触る変数はここに集めてある ("# [CONFIG]" で検索)
# ==============================================================================
# 後でまとめて設定ファイル(throttle_pivot.json のようなもの)に移す予定の変数には、すべて [CONFIG] を付けてある。
# 座標の約束: x = 右が+ / y = 上が+ / z = 手前が+ (SteamVRのシート座標, 単位はメートル)。
#             位置を (右, 上) で書く変数は、右と上が+、メートルは HUD_SCALE=1.0 のときの値。

# --- HUD板(1枚の板)の位置と大きさ -------------------------------------------------
# 基準点 = 下の「操作インジゲータ」「通知インジゲータ」の位置を測る原点。z が板の奥行き位置 (頭からの距離)。
HUD_PLATE_POS = (0.0, -0.13, -0.55)        # [CONFIG] 基準点 (x, y, z) [m]。y を上げると HUD 全体が上へ (前回 -0.225 は低すぎた)
                                           #   0.1.60: x を 0.02 から 0 に (左右の真ん中)。x, y を使うのは HUD_CENTER = 'low' のときだけ。
                                           #   'eye' のときは基準点を基準の目の真正面に置く (z だけ使う)
HUD_CENTER = 'eye'                         # [CONFIG] (0.1.14) HUD の中心の位置。Y キーで切り替え:
                                           #   'eye' (0.1.60 から既定) = 窓の中心 (十字線) を基準の目の真正面に合わせる (SACC と同じ。
                                           #         ユーザーの決定: HUD の基準は目の高さ。基準点・窓の中心・十字線が前後の一直線に並ぶ)
                                           #   'low' = HUD_PLATE_POS のまま (目より下。フラットのゲームの画面にかぶりにくい。オプション)
HUD_RECENTER_ENABLED = False              # [CONFIG] (0.1.61) RECENTER (H キー / コンフィグの POSITION ▸ RECENTER) で、今の頭の位置を基準の目にするか。
                                           #   ユーザーの決定 (2026-12-05): 自動で左右・上下を頭に合わせるのはやめ、手で合わせる (HUD UP / DOWN、
                                           #   VC コンソールの「HUD の上下」)。False のときは保存した基準の目も使わない (シート座標の原点が基準の目)。
                                           #   コンフィグの POSITION の 2 番は POS RESET になる
HUD_CENTER_LOW_ADJUST_M = (0.0, 0.0)       # [CONFIG] 'low' のときの微調整 (右, 上) [m]。, / . キーで探した値をここに書く
HUD_CENTER_EYE_ADJUST_M = (0.0, 0.0)       # [CONFIG] 'eye' のときの微調整 (右, 上) [m]。同上
HUD_PLATE_CENTER_ON_CORE = False           # [CONFIG] (0.1.17) True = 窓を HUD の中心 (十字線) を真ん中にした対称の大きさにする (HUD_PLATE_SIZE_M = None のとき)。False = 中身ぎりぎりの窓 (0.1.16 まで)
HUD_CENTER_CORE_SKIP = ('dbg_', 'font_')   # [CONFIG] (0.1.16) HUD の中心を決めるときに数えない通知の段 (id がこの文字で始まる段。デバッグ用・文字テスト用)
HUD_CENTER_NUDGE_M = 0.005                 # [CONFIG] , / . キー1回で上下に動かす量 [m] (0.55m 先なら約 0.5°)
HUD_SCALE = 0.85                            # [CONFIG] HUD全体の大きさの倍率 (基準点を中心に、部品も間隔もまとめて拡大縮小)
HUD_METERS_PER_PIXEL = 0.12 / 512.0        # [CONFIG] 1px の実寸 [m] (HUD_SCALE=1.0 のとき)
HUD_PLATE_SIZE_M = None                    # [CONFIG] 板(窓)の大きさ (幅, 高さ)[m]。None = 中身に合わせて自動。数値にすると窓の外ははみ出さず切れる
HUD_PLATE_MARGIN_PX = 48                   # [CONFIG] 窓の大きさが自動のとき、中身の周囲に足す余白 [px]。奥行き表示で絵が動ける範囲 (窓の外は切れる)

# --- (0.1.60) 配置表による置き方 ---------------------------------------------------------
# 「基準点から動かない盤の土台」(板) に部品を置く。基準点 = 板の中心 = 覗く窓の中心 = 十字線。
# 部品の位置は度 (HUD_PART_POS_DEG)。板の上の位置は 右 x = d * tan(水平角)、上 y = d * tan(垂直角) (d = 基準の目から板まで、既定 0.55 m)。
# HUD_SCALE を変えても、部品の向き (角度) は変わらない。
# ※ 呼び方 (2026-12-03、ユーザーと確認): 「板」= 0.55 m 先の部品を並べる面 (正方形)。「覗く窓」= 目のすぐ手前の覗く枠
#   (FAR の切り取りの基準)。「遠くの HUD」= 板の絵を 20 m 先にあるように見せたもの (覗いた先の景色)。
#   0.1.59 までは板と窓が同じ四角だった。'table' では板 (大きい) と窓 (今までの大きさ) を分ける。
HUD_LAYOUT = 'table'                       # [CONFIG] 'table' (既定) = 下の HUD_PART_POS_DEG に置き、窓を基準点のまわりで対称にする /
                                           #   'auto' = 0.1.59 までの置き方 (HUD_INDICATOR_OFFSET と HUD_NOTICE_OFFSET から並べ、窓は中身の大きさ)
HUD_BOARD_BASE_M = (0.438, 0.438)          # 'table' の板 (部品を並べる盤の土台。0.55 m 先の面) の元の大きさ (幅, 高さ) [m、実寸]。
                                           #   Blender の土台の対称スペース (0.536 x 0.463) の幅で正方形 (テクスチャも正方形。ユーザーの決定
                                           #   2026-12-03)。部品と余白 (HUD_PLATE_MARGIN_PX) が入らないときは、対称のまま自動で広げる。
                                           #   覗く窓より小さくはしない。板の大きさは覗く窓に合わせて決まるもので、設定にはしない
                                           #   0.1.60 (実機テストの後): 0.536 → 0.438 (覗く窓の幅の正方形)。0.536 だと板が 4036 x 4036 px になり、
                                           #   描き直しが 0.1.59 より約 4 割重かった (テストキットで計測)。倍率 0.7 で部品は 0.438 に入る
                                           #   (窓を機種に合わせて小さくするときは、板の上の部品の位置を微調整する予定)
HUD_WINDOW_BASE_M = (0.438, 0.391)         # 'table' の覗く窓の元の大きさ (幅, 高さ) [m、0.55 m 先の面に写した大きさ]。0.1.59 までの窓と同じ。
                                           #   「覗く窓」= ユーザーの言う、目のすぐ手前の覗く枠。'far' / 'fakefar' は、目からこの窓を通して
                                           #   見える範囲だけ遠くの HUD を描く (外は切れる)。頭を動かすと視差で板の別の所が見えるので、
                                           #   窓より大きい板の全体を見渡せる。窓の中心は基準点 (= 十字線) で、上下左右とも対称。
                                           #   コードでは窓を板の面に写して持つ (目から見た角度が同じなので切り取りも同じ)
HUD_WINDOW_SCALE = 1.0                     # [CONFIG] 覗く窓の全体の大きさ (縦横まとめての倍率)。'hud.window_scale' (プロファイル・GUI・コンフィグ POSITION ▸ HUD ▸ WIN SIZE)。ユーザーの決定: 配置で設定にするのは
                                           #   窓の大きさだけで、「全体」と「横」の 2 つに分ける (設計を簡単にするため)。機種に合わせて小さくする用
HUD_WINDOW_WIDTH_SCALE = 1.0               # [CONFIG] 覗く窓の横の大きさ (横幅だけに掛ける倍率。全体の倍率の上に掛ける)。'hud.window_width_scale' (WIN WIDTH)。
                                           #   どちらも実行中にその場で変わる (切り取りの四角とふちの線だけが変わり、板・部品の角度・倍率は変わらない)。
                                           #   起動時の大きさはログに出る
HUD_PART_POS_DEG = {                       # [CONFIG] 'table' の部品の中心の向き (水平角 右+, 垂直角 上+) [度]。基準の目から見た角度。
                                           #   ユーザーの決定 (2026-12-03): 配置は度で書く。板の距離 (HUD_PLATE_POS の z) を変えても角度は保つ。
                                           #   値は配置表 2026-12-03 (確定版) の実寸を atan(実寸 / 0.55 m) で度にしたもの。キーは部品の名前か通知の段の id
    'indicator': (-13.65, -10.50),         #   操作インジゲータ。0.1.60: 実機の写真 (ユーザー 2026-12-03) で外に見えたので、×0.7 の後で 1° 内側へ (表は -15.08)
    'log': (-17.44, 14.30),                #   デバッグログ。大きさは HUD_LOG_SIZE_M
    'clock': (-15.11, -5.05),              #   時計の段。0.1.60: 実機 (ユーザー 2026-12-03 23:07) でインジゲータと時計を SACC に合わせて上へ。×0.7 の後で 2° 上 (表は -7.91 / -13.36)
    'B': (14.24, 1.49),                    #   B の段 (BRAKE / MNVR)。0.1.60: 右の列は ×0.7 の後で 0.5° 内側へ (表は 14.95。写真で SACC のラダーの端より外)
    'cruise': (14.24, -2.53),              #   CRUISE の段 (表は 14.95)
    'cfg': (0.0, -8.6),                    #   コンフィグの段。0.1.60: クロスヘアの真下へ (ユーザー 2026-12-03 の案。HUD_PART_ANGLE_SCALE 0.7 を
                                           #   掛けて約 -6°)。配置表の位置は (15.25, 20.88)。動かすときはこの 1 行だけ書き換える
    'version': (15.68, 18.07),             #   版の表記 (表は 16.39)
    'bank': (0.0, -15.0),                  #   0.1.61: バンク角の目盛り (弧) のいちばん下の点。十字線を中心にした弧 (SACC のクロスヘアの下)
    'dbg_top': (0.0, 27.0),                #   0.1.61: デバッグ用の段 (十字キーの数値) の積み始め (いちばん上の段の上端の真ん中)。十字線の上の空き
    'dbg_low': (-5.5, -17.5),              #   0.1.61: デバッグ用の段 (トリガーの区間・パネルの階層・フォントの確かめ) の積み始め。コンフィグの段の下
                                           #   (少し左へ: パネルの階層の段が長く、右の通知の段にかかるため)
}
HUD_BANK_SCALE = True                      # [CONFIG] (0.1.61) クロスヘアの下にバンク角の目盛り (十字線を中心にした弧の上の短い線) を出す。
                                           #   ユーザー 2026-12-05: SACC の目盛り。機体の角度をつかみやすくする目安。指す印 (△) は動かせないので出さない
HUD_BANK_TICKS_DEG = (10, 20, 30)          # [CONFIG] (0.1.61) 目盛りのバンク角 [度] (左右に同じ角度で出す)
HUD_BANK_LONG_DEG = (30,)                  # [CONFIG] (0.1.61) 長い線にする角度
HUD_BANK_TICK_M = (0.008, 0.014)           # [CONFIG] (0.1.61) 線の長さ (短い, 長い) [m、0.55 m 先の実寸]
HUD_BANK_LINE_PX = 3                       # [CONFIG] (0.1.61) 線の太さ [px]
HUD_DEBUG_ROW_PLACE = [                    # [CONFIG] (0.1.61) 'table' でデバッグ用の段を積む場所 (id の頭, HUD_PART_POS_DEG のキー)。上から順に最初に合ったもの。
    ('dbg_trg', 'dbg_low'),                #   通知の列の下に積むと、通知の段 (HUD_IND_SLOTS) を足したぶん板からはみ出した (ユーザー 2026-12-05)ので、
    ('dbg_pnl', 'dbg_low'),                #   空いている十字線の上と下に分けて積む。段の真ん中を積み始めの水平角にそろえる
    ('font_', 'dbg_top'),                  #   フォントの確かめは十字線の上 (下は覗く窓の外に出るため)
    ('dbg_', 'dbg_top'),
]
HUD_PART_ANGLE_SCALE = 0.7                 # [CONFIG] HUD_PART_POS_DEG の角度に一律に掛ける倍率 (部品の密度)。1.0 = 配置表のまま /
                                           #   小さいほど部品が十字線の方へ寄る (大きさは変えない)。ユーザーの実機の所感 (2026-12-03、VRChat の SACC):
                                           #   配置表の ±15° は SACC 自身の部品 (約 ±10°) より外側に見える → 0.7 から試す
HUD_LOG_SIZE_M = (0.1321, 0.1195)          # [CONFIG] 'table' のデバッグログの大きさ (幅, 高さ) [m、実寸]。行数はこの高さに入る数
HUD_CFG_VERSION_REF = 'abs'                # [CONFIG] 'table' のコンフィグの段と版の表記の置き方 (#145/026 の決定: 絶対角度が主、B 基準は補助):
                                           #   'abs' (既定) = HUD_PART_POS_DEG の位置 (配置表の絶対の角度)
                                           #   'b_top' = B の段の上端から HUD_ABOVE_B_M の間隔で上に置く (B の大きさが変わってもついてくる)
HUD_ABOVE_B_M = {                          # [CONFIG] 'b_top' のときの (B の中心から右へのずれ, B の上端からその部品の下端までの間隔) [m、実寸]
    'version': (0.0149, 0.1485),
    'cfg': (0.0030, 0.1774),
}
HUD_ROW_OWN_PLACE_IDS = ('cfg', 'clock')   # [CONFIG] 'table' で、通知の列 (B → CRUISE → その下に積む段) に数えない段の id。
                                           #   HUD_PART_POS_DEG に無い段 (デバッグ用など) は、列のいちばん下の段の下に左揃えで積む
HUD_LAYOUT_LOG = True                      # [CONFIG] 'table' のとき、起動時に窓の大きさと部品の中心をコンソールに 1 行で出す
# --- 画質 (解像度となめらかさ) ---------------------------------------------------------
# HUD は3段階で描く: 内部の絵 (HUD_RENDER_SCALE 倍の細かさ) → 縮小・拡大して出力テクスチャへ → SteamVR が画面へ。
# 縮小するときはミップマップ (前もって作った 1/2, 1/4... の絵) を使うので、小さく描いてもガビガビ・ちらつきが出にくい。
HUD_RENDER_SCALE = 1.5                     # [CONFIG] 内部の絵の細かさ。1.0 = 以前と同じ / 1.5 / 2.0 = 縦横2倍 (文字や線がなめらか)。
                                           #          上げるほど CPU の仕事が増える (スティックを動かしている間、1フレームあたり
                                           #          1.0 で約2ms / 1.5 で約4ms / 2.0 で約7ms の目安。操縦の反応が重くなったら下げる)
                                           #          px で書く設定 (段の高さなど) は 1.0 のときの値のままでよい (自動で掛ける)
HUD_TEXTURE_SCALE = None                   # [CONFIG] SteamVR に渡すテクスチャの解像度。None = 自動 (ヘッドセットの画素の細かさに合わせる)
                                           #          数値なら 1px(HUD_RENDER_SCALE=1.0 のとき) あたりの倍率 (1.0 = 以前の 1.0 と同じ)
HUD_TEXTURE_OVERSAMPLE = 2.0               # [CONFIG] 自動のときの余裕。必要な画素の何倍にするか。ぼやけて見えるなら上げる (2.0～3.0)
HUD_MIPMAP_MAX_LEVEL = 1                   # [CONFIG] 縮小用の絵を何段まで使うか。1 = 1/2 まで (くっきり) / 2 = 1/4 まで / 0 = 使わない (ガビガビ)
HUD_OPACITY = 0.85                         # [CONFIG] (AC風テスト。元は 0.65) HUD (線・文字・記号) の不透明度。SACC 風に少し透かす。0.8～1.0
                                           #          薄板 (HUD_PANEL_ALPHA) とデバッグ用の縦線は、この値では薄くならない
HUD_SOFTNESS = 0.15                         # [CONFIG] 縮小したときのやわらかさ。0 = いちばんくっきり / 0.25 = 少しやわらか / 0.5 = やわらか
                                           #          (小さく見えるほど自動でなめらかになる。その上に足すぼかしの量)
HUD_DEBUG_EDGE_PX = 8                      # [CONFIG] デバッグ用: 板(表示枠)の左右の端に描く縦線の太さ [px]。0 = 描かない
HUD_DEBUG_EDGE_COLOR = (24, 24, 24, 255)   # [CONFIG] その縦線の色 (r, g, b, a) 黒～黒に近い灰色
HUD_DEBUG_EDGE_INNER_COLOR = (96, 96, 96, 255)   # [CONFIG] 縦線のすぐ内側に足す細い線 (太さは半分) の色。None = 描かない
HUD_MAX_FPS = 120.0                        # [CONFIG] HUD を描き直す最大回数 [回/秒] (画面の更新が分からないときの上限)
HUD_OVERLAY_SORT_ORDER = 1000000            # [CONFIG] HUD の描画順の番号。大きいほど他のオーバーレイより上に描かれる。
                                           #          他のオーバーレイに隠れるなら、さらに大きくする (最大 4294967294)
HUD_THREADED = True                        # [CONFIG] True = HUD を専用の処理(スレッド)で、画面の更新(vsync)ごとに1回描く。
                                           #          操縦の処理のタイミングに左右されないので、頭を動かしたときのかくつきが減る
HUD_RENDER_AFTER_VSYNC_SEC = 0.001         # [CONFIG] vsync の何秒後に描き始めるか (専用スレッドのとき)

# --- 色 (下の通知の段でも使うので、先に定義しておく) -------------------------------------
HUD_COLOR_GREEN = (130, 255, 180, 255)      # [CONFIG] 通常のHUDの緑 (AC風テスト: ミント。元は (0, 255, 42, 255))
HUD_COLOR_YELLOW = (221, 204, 52, 255)     # [CONFIG] 黄色 (Bmark.png と同じ色)
HUD_BAR_COLOR_NORMAL = (130, 255, 180)     # [CONFIG] (AC風テスト。元は None) スロットルバーの通常色 (r, g, b)。None = throttlebar_pixel.png の色
HUD_BAR_COLOR_YELLOW = (206, 206, 39)      # [CONFIG] スロットルバーが黄色のときの色 (#CECE27)
HUD_BAR_YELLOW_WHEN = ['sig:cece27', 'sig:throttle_over_limit']   # [CONFIG] バーを黄色にする条件 (信号の名前のリスト。どれか1つで黄色)

# --- 操作インジゲータ (スロットルゲージ + ボックス + 十字 + yaw線) -----------------------
HUD_INDICATOR_OFFSET = (-0.13, -0.035)     # [CONFIG] 中心の位置 (基準点から 右, 上) [m]
HUD_INDICATOR_PANEL_PAD_PX = 12            # [CONFIG] 操作インジゲータの薄板の、部品の周りの余白 [px] (通知の段は HUD_PANEL_MARGIN_PX)

# --- デバッグログ (操作インジゲータの上、左揃え。SACC のログ表示のようなもの) -----------------------
# コンソール (CMD) に print した文字を、そのまま HUD にも出す (コンソールの表示はログとして残る)。
# 新しい行ほど下 (操作インジゲータのすぐ上)。古い行は上へ押し出され、HUD_LOG_HOLD_SEC で消える。
# Hornet フォントは大文字だけで '[' ']' なども無い。Hornet に無い文字は HUD_LOG_FONT_JP で描く。
# 英数字は HUD_LOG_FONT (Hornet)、日本語などは HUD_LOG_FONT_JP (Windows の日本語フォント) で描く。
# コンソールの L キー (コマンド 'hud_log_toggle') でログの行を隠す / 出す。プログラムからは hud_log('文字')。
HUD_LOG_ENABLED = True                     # [CONFIG] HUD にデバッグログを出すか
HUD_LOG_CAPTURE_PRINT = True               # [CONFIG] True = print した文字を全部 HUD にも出す / False = hud_log() で送ったものだけ
HUD_LOG_CAPTURE_STDERR = False             # [CONFIG] エラーの出力 (Python のエラーの詳細など) も HUD に出す
HUD_LOG_LINES = None                       # [CONFIG] 表示する行数。None = 自動 (上端がバージョン表記の高さを越えない数)。
                                           #   この高さの場所を最初から取っておく (行が増えても板の大きさは変わらない)
HUD_LOG_WIDTH_PX = None                    # [CONFIG] ログの幅 [px] (HUD_RENDER_SCALE=1.0 のとき)。長い行はこの幅で折り返す。
                                           #   None = 自動 (左端から通知の列の手前まで)
HUD_LOG_FONT_PX = 30                       # [CONFIG] 文字の大きさ [px] (同)。小さいと実機では読めない (22 は読めなかった)
HUD_LOG_LINE_PITCH = 1.25                  # [CONFIG] 行の間隔 (文字の大きさの何倍)
HUD_LOG_LARGE_SCALE = 1.5                  # [CONFIG] 「大きく」表示 (L キーで 普通 → 大きく → 隠す) の文字の倍率。
                                           #   場所は普通と同じ (行数が減る)。読みたいときだけ大きくする
HUD_LOG_OPACITY = 1.0                      # [CONFIG] ログの文字の不透明度 (HUD_OPACITY の代わり。小さい文字は透かすと読めない)
HUD_LOG_GLOW = False                       # [CONFIG] ログの文字ににじみ (HUD_GLOW_* / HUD_SOFTEN_PX) を付けるか。小さい文字はぼやけるので False
HUD_LOG_PANEL_ALPHA = 0.45                 # [CONFIG] ログの裏の薄板の濃さ (HUD_PANEL_ALPHA の代わり。明るい景色の上でも読めるよう濃いめ)
HUD_LOG_GAP_PX = 10                        # [CONFIG] 操作インジゲータ (の薄板) とのすき間 [px]
HUD_LOG_HOLD_SEC = 15.0                    # [CONFIG] 1行を出しておく秒数。0 = 消さない (新しい行に押し出されるまで残る)
HUD_LOG_WRAP_MAX = 6                       # [CONFIG] 長い1回分の表示を何行まで折り返すか (超えた分は '...' で切る。0.1.12 までは 4)
HUD_LOG_CLIP = False                       # [CONFIG] (0.1.14) False = ログは HUD の窓 (板) の形で切り抜かない (頭を動かしても端で切れない)。
                                           #   遠くに見せる処理 ('fakefar') は HUD と同じ。True = 0.1.13 までと同じく窓で切り抜く
HUD_LOG_OFFSET_PX = (0, 0)                 # [CONFIG] (0.1.14) ログの置き場所を自動の位置から (右, 上) [px] ずらす (HUD_RENDER_SCALE=1.0 のとき)。
                                           #   窓の外へ出すと、窓 (と絵) がそのぶん大きくなる
HUD_LOG_SHORTEN = True                     # [CONFIG] (0.1.13) HUD に出すときだけ、括弧 () （） の中の説明を省いて短くする。コンソールは全文のまま
HUD_LOG_FONT = 'hornet_bold'               # [CONFIG] 英数字のフォント (HUD_FONT_FILES の名前)
HUD_LOG_FONT_JP = 'jp'                     # [CONFIG] 日本語などのフォント (HUD_FONT_FILES の名前)
HUD_LOG_JP_SCALE = 0.95                    # [CONFIG] 日本語の文字の大きさの倍率 (英数字と高さが合わなければ変える)
HUD_LOG_COLOR = (130, 255, 180, 255)        # [CONFIG] 通常の文字の色 (AC風テスト。元は (0, 255, 42, 255))
HUD_LOG_COLOR_RULES = [                    # [CONFIG] この文字を含む行はこの色 (上から順に最初に合ったもの)
    ('Error', (255, 90, 60, 255)),
    ('Warning', (221, 204, 52, 255)),
]
HUD_LOG_PANEL = True                       # [CONFIG] 文字の裏に薄板 (HUD_PANEL_*) を敷く (HUD_PANEL_ENABLED が True のとき)
HUD_LOG_START_MODE = 'normal'              # [CONFIG] 起動時のログの表示: 'normal' (普通) / 'large' (大きく) / 'hidden' (隠す)。L キーで順に切り替え

# --- バージョン表記 (通知の段の数段上 = HUD の右上の端。これより上には今のところ何も置かない) --------------
HUD_VERSION_SHOW = True                    # [CONFIG] 出すか
HUD_VERSION_ROWS_ABOVE = 5.0               # [CONFIG] (実機で 5 に決めた) 通知の1段目 (Bマーク) の上端から、何段ぶん上に置くか (段の高さ + すき間 を1段)
HUD_VERSION_ALIGN = 'right'                # [CONFIG] 'right' = HUD の右端に右揃え (いちばん右まで出ている部品の右端) /
                                           #   'notice' = 通知の列の揃え (HUD_NOTICE_ALIGN) に合わせる
HUD_VERSION_FONT_PX = 34                   # [CONFIG] 文字の大きさ [px] ('V0.1.1' だけなので大きめ)
HUD_VERSION_COLOR = (130, 255, 180, 255)    # [CONFIG] (AC風テスト。元は (0, 255, 42, 255))
HUD_VERSION_PANEL = True                   # [CONFIG] 裏に薄板を敷く

# --- 起動時の表示 (HUD の中央に大きくシステム名とバージョン。しばらくして消える) --------------------------
HUD_SPLASH_SEC = 5.0                       # [CONFIG] 出しておく秒数 (消える時間を含む)。0 = 出さない。コマンド 'hud_splash' でもう一度出せる
HUD_SPLASH_FADE_SEC = 1.0                  # [CONFIG] 最後の何秒で薄くしながら消すか
HUD_SPLASH_OFFSET = None                   # [CONFIG] 中心の位置 (基準点から 右, 上) [m]。None = 自動 (板の左右の真ん中、
                                           #   上下はバージョン表記の下～通知の1段目の上の空き = 他の部品と重ならない所。ログは隠れる)
HUD_SPLASH_TITLE_PX = 84                   # [CONFIG] システム名の大きさ [px]
HUD_SPLASH_SUB_PX = 34                     # [CONFIG] その下のバージョンの行の大きさ [px]
HUD_SPLASH_COLOR = (130, 255, 180, 255)     # [CONFIG] (AC風テスト。元は (0, 255, 42, 255))
HUD_SPLASH_OPACITY = 1.0                   # [CONFIG] 文字の不透明度 (HUD_OPACITY の代わり。見やすさ優先で 1.0)
HUD_SPLASH_PANEL_ALPHA = 0.75              # [CONFIG] 裏の板の濃さ。後ろの HUD の部品や明るい景色を隠して読みやすくする。0 = 板なし
HUD_SPLASH_HIDE_LOG = True                 # [CONFIG] 出している間はデバッグログを隠す (重なるため。ログの行は残っていて、消えた後に出る)

# --- システム通知インジゲータ (一番上の段 = Bマーク。下へ段が増える) ------------------------
HUD_NOTICE_OFFSET = (0.13, 0.035)          # [CONFIG] 1段目(いちばん上)の中心の位置 (基準点から 右, 上) [m]
HUD_NOTICE_ROW_GAP_PX = 10                 # [CONFIG] 段と段のすき間 [px]
HUD_NOTICE_ROW_HEIGHT_PX = 64              # [CONFIG] 通知の段の高さ [px] (Bマークも文字の段もこの高さにそろえる)。段ごとの 'height' で上書きできる
HUD_NOTICE_ALIGN = 'left'                  # [CONFIG] 段の左右の揃え: 'left' (SACC と同じ) / 'center' / 'right'
HUD_NOTICE_PART_GAP_PX = 14                # [CONFIG] 1つの段の中で、部品 (例: 枠付き CRUISE と 55%) の間のすき間 [px]

# 通知の段の定義 ―― 段は1つずつ「段を作る関数」(hud_row_...) で作り、HUD_NOTICE_ROWS に並べた順に上から出す。
#   中身を書き換えるときはその関数だけ直す。並び替えは HUD_NOTICE_ROWS の中の順番を入れ替えるだけ。
#   新しい段を作るときは、下の関数をまねて hud_row_なにか() を作り、HUD_NOTICE_ROWS に足す。
#
# 段 (dict) に書けるキー:
#   'id'          名前 (自由。段ごとに別の名前にする)
#   'on'          この段を出す条件。下の「信号」の名前のリスト (どれか1つでも ON なら出る)
#   'hold_sec'    条件が消えたあとも残す秒数。0 = 押している間だけ。既定 0
#   'color'       通常の色 (文字・recolor画像用)。既定は緑 HUD_COLOR_GREEN
#   'color_rules' 色を変える条件。[{'when': [信号...], 'color': 色}, ...] 上から順に最初に合ったものを使う
#   'panel'       この段に半透明の薄板を付けるか。既定 True (HUD_PANEL_ENABLED が True のとき)
#   'height'      この段だけ高さ [px] を変える (既定 HUD_NOTICE_ROW_HEIGHT_PX)
#   'space_after_px' この段の下に足す空き [px] (段のすき間とは別)。既定 0
#   'parts'       段の中身。左から順に並べる部品のリスト (間は HUD_NOTICE_PART_GAP_PX)。部品に書けるキー:
#       'image'      画像ファイル名 (media/hotas_sacc/ か media/)。'recolor': True で 'color' の色に塗る
#       'text'       文字。{btn:名前} は仮想ボタン記号 (HUD_BUTTON_GLYPHS)。'font' 'size' 'btn_scale' も使える
#       'text_fn'    文字を毎回作る関数 (下の hud_text_... のようなもの)。値の辞書を受け取り、文字列を返す
#       'reserve'    この文字列が入るだけの幅を最初から取っておく (例 '100%')。数字が変わっても幅が増減しない
#       'align'      'reserve' の幅の中での寄せ方: 'right' (既定) / 'left' / 'center'
#       'box'        True で部品全体を □ の枠で囲む (SACC の LIMIT のような表示)
#       'on'         (0.1.42) 信号の名前のリスト。どれかが ON の間だけこの部品を見せる (OFF の間も場所は空けておく。
#                    薄板は見えている部品の幅だけ)。書かなければいつも見せる。段の 'on' には部品の信号も入れておくこと
#   ('parts' を書かずに 'image' や 'text' 'box' を段に直接書くと、部品1つの段になる)
#
# 信号の名前 ('on' や 'color_rules' に書く):
#   'sig:always'           いつも ON
#   'sig:font_test'        HUD_FONT_TEST が True の間 ON (確認用に段を出しておく)
#   'sig:cruise'           クルーズ中 (0.1.42 DriveAssist。0.1.41 までは予約)
#   'sig:mnvr'             (0.1.42) パネルの項目で "hud": "mnvr" のボタンを押している間 (+ HUD_MNVR_HOLD_SEC)
#   'sig:brake'            (0.1.42) ブレーキが効いている間 (+ HUD_BRAKE_HOLD_SEC)、または "hud": "brake" の項目のボタン
#   'vbtn:22'              vJoy の仮想ボタン 22 番が押されている (番号は自由。出力した vJoy ボタンを自動で見張る)
#   'sig:left_app_menu'    左コントローラーのアプリメニュー
#   'sig:pov_mode'         十字キーモード中
#   'sig:cece27'           set_cece27(True) で入る状態
#   'sig:throttle_over_limit' スロットルがリミッターの制限値(80%)を超えている
#   'sig:stick_grab'       右グリップでスティックをつかんでいる
#   'sig:throttle_grab'    左グリップでスロットルをつかんでいる
#   'sig:trigger_zone'     (0.1.26) どちらかのトリガーが戻り (TRIGGER_RELEASE) より引かれている (TRIGGER_HUD)
# 'text_fn' が受け取る値 (Joystick.update() が毎フレーム渡す):
#   'throttle' 0.0～1.0 / 'cruise_power' 0.0～1.0 (クルーズで保つ値。クルーズ中でなければスロットルの値) / 'cruise_center' True/False


def hud_text_cruise_power(v):
    """CRUISE の横に出す値。センタークルーズなら 'C'、それ以外は '55%' のような百分率。"""
    if v.get('cruise_center'):
        return 'C'
    p = v.get('cruise_power')
    if p is None:
        return '--%'
    return '{}%'.format(int(round(max(0.0, min(1.0, float(p))) * 100)))


HUD_BMARK_TEXT = 'MNVR'                     # [CONFIG] (0.1.40) 特殊機動の印の文字 ('MNVR' 'SNAP' など好きな文字列)。None なら元の絵 (Bmark.png) の段 (BRAKE は出ない)
HUD_BMARK_BOX = True                       # [CONFIG] (0.1.40) 文字を枠で囲む (CRUISE と同じ枠)
HUD_BRAKE_TEXT = 'BRAKE'                   # [CONFIG] (0.1.42) ブレーキの印の文字。None = ブレーキの印を出さない
HUD_BMARK_COLOR = HUD_COLOR_YELLOW         # [CONFIG] (0.1.42) MNVR と BRAKE の文字と枠の色 (SACC と同じ黄色。0.1.41 までは緑だった)
HUD_BMARK_ORDER = ['mnvr', 'brake']        # [CONFIG] (0.1.42) 段の中の並び (左から)。'mnvr' / 'brake'
HUD_MNVR_HOLD_SEC = 1.5                    # [CONFIG] (0.1.42) MNVR の印を、ボタンを離してから残す秒数 (0.1.41 までの Bマークと同じ)
HUD_BRAKE_HOLD_SEC = 0.3                   # [CONFIG] (0.1.42) BRAKE の印を、ブレーキが 0 に戻ってから残す秒数
HUD_BMARK_APP_MENU_FALLBACK = True         # [CONFIG] (0.1.42) 左パネルが無いプロファイルでは、0.1.41 までと同じく左のアプリメニュー (Y) を押すと MNVR を出す


HUD_IND_SLOTS = 4                          # [CONFIG] (0.1.61) CRUISE の下に取っておく、自分で決める通知の段の数 (ユーザー 2026-12-04)。
                                           #   中身はプロファイルの 'hud.indicators' (並べた順に上から)。段の数より多い分は出ない。
                                           #   出ていない段も場所は取る (SACC の LIMIT / GEAR DOWN / FLAPS のように場所が決まっている)。
                                           #   デバッグ用の段 (十字キーの数値など) はこの下に積む。0 = 使わない
HUD_IND_RESERVE = 'GEAR DOWN'              # [CONFIG] (0.1.61) 通知の段の幅を決める文字 (長い名前はこれより広がる)
HUD_IND_SEC = 2.0                          # [CONFIG] (0.1.61) 'pulse' の項目を、ボタンを離してから残す秒数 (項目の "sec" が優先)
HUD_IND_MODES = ('pulse', 'toggle')        # (0.1.61) 'pulse' = 押している間 + sec 秒 / 'toggle' = 押すたびに出す・消すを切り替える
HUD_INDICATORS = []                        # [CONFIG] (0.1.61) プロファイルに 'hud.indicators' が無いときの一覧。書き方:
                                           #   [{"label": "GEAR", "buttons": [9], "mode": "pulse", "sec": 2.0},
                                           #    {"label": "AUTO PILOT", "buttons": [21], "mode": "toggle"}]
                                           #   label = HUD に出す文字 (英大文字・数字)。buttons = 見張る vJoy のボタンの番号
                                           #   (パネルでもパッドでも、そのボタンが出たら光る)。パネルの項目に "hud": "GEAR" (label か id) と書いても光る。
                                           #   ゲームの状態 (ギアが下りているか) は読めないので、操作をしたという印として出す


def hud_indicator_defs(settings):
    """(0.1.61) 'hud.indicators' (無ければ HUD_INDICATORS) を読み、[{'key', 'label', 'buttons', 'mode', 'sec'}] にする。
    おかしい行は飛ばして警告の文を返す。返り値 = (一覧, 警告のリスト)。key = id か label を大文字にしたもの (パネルの "hud" と比べる)。"""
    raw = (settings or {}).get('hud.indicators', HUD_INDICATORS)
    out, warns = [], []
    if raw is None:
        return out, warns
    if not isinstance(raw, list):
        return out, ["hud.indicators は一覧 ([...]) です ({})".format(type(raw).__name__)]
    for i, d in enumerate(raw):
        if not isinstance(d, dict):
            warns.append("hud.indicators の {} 番目は {{...}} ではないので飛ばします".format(i + 1))
            continue
        label = str(d.get('label') or '').replace('\\n', ' ').replace('\n', ' ').strip().upper()
        if not label:
            warns.append("hud.indicators の {} 番目に label が無いので飛ばします".format(i + 1))
            continue
        btns = d.get('buttons', [])
        if isinstance(btns, int) and not isinstance(btns, bool):
            btns = [btns]
        if not isinstance(btns, list):
            btns = []
        btns = [b for b in btns if isinstance(b, int) and not isinstance(b, bool) and 1 <= b <= 128]
        mode = d.get('mode', 'pulse')
        if mode not in HUD_IND_MODES:
            warns.append("hud.indicators の {} の mode は {} のどれか ({!r})。pulse にします".format(label, ' / '.join(HUD_IND_MODES), mode))
            mode = 'pulse'
        try:
            sec = max(0.0, min(60.0, float(d.get('sec', HUD_IND_SEC))))
        except (TypeError, ValueError):
            sec = float(HUD_IND_SEC)
        key = str(d.get('id') or label).strip().upper()
        out.append({'key': key, 'label': label, 'buttons': btns, 'mode': mode, 'sec': sec})
    if len(out) > int(HUD_IND_SLOTS):
        warns.append("hud.indicators は {} 個まで出せます (HUD_IND_SLOTS)。{} 個目からは出ません".format(int(HUD_IND_SLOTS), int(HUD_IND_SLOTS) + 1))
    return out, warns


def hud_rows_indicators():
    """(0.1.61) 自分で決める通知の段 (ind1 〜)。枠付きの緑の文字。中身は values['ind'] (段ごとの文字)、出すかは 'sig:ind<番号>'。"""
    rows = []
    for k in range(int(HUD_IND_SLOTS)):
        rows.append({'id': 'ind{}'.format(k + 1), 'on': ['sig:ind{}'.format(k + 1)], 'panel_fit': True,
                     'parts': [{'text_fn': (lambda v, k=k: ((v.get('ind') or [])[k:k + 1] or [' '])[0] or ' '),
                                'box': True, 'reserve': HUD_IND_RESERVE, 'align': 'left'}]})
    return rows


def hud_row_bmark():
    """1段目: 特殊機動 (MNVR) とブレーキ (BRAKE) の印 (01 の 3.7: 別々にオンオフ、パネルから操作したときだけ出す)。
    (0.1.40) HUD_BMARK_TEXT に文字があれば、絵の代わりにその文字を出す (フォントに無い字は出ない。Hornet は英大文字と数字が安全)。
    (0.1.42) MNVR と BRAKE を 1 つの段の 2 つの部品にした。部品の 'on' で別々に出る (出ていない方の場所は空けておく)。
      'sig:mnvr'  パネルの項目で "hud": "mnvr" と書いた項目のボタンを押している間。左パネルが無いプロファイルでは
                  左のアプリメニュー (HUD_BMARK_APP_MENU_FALLBACK)。
      'sig:brake' ブレーキ (DriveAssist) が効いている間、または "hud": "brake" と書いた項目のボタンを押している間。
    消えるまでの残り時間 (HUD_MNVR_HOLD_SEC / HUD_BRAKE_HOLD_SEC) は Joystick.update() が信号に入れる (部品ごとに違うので、段の 'hold_sec' は 0)。
    HUD_BMARK_TEXT = None なら 0.1.39 までの絵 (Bmark.png) を 'sig:mnvr' の間だけ出す。"""
    row = {'id': 'B', 'on': ['sig:mnvr', 'sig:brake'], 'color': HUD_BMARK_COLOR,
           'space_after_px': HUD_NOTICE_ROW_HEIGHT_PX}      # SACC の BRAKE のように、下の段との間を1段分あける
    if not HUD_BMARK_TEXT:
        row['on'] = ['sig:mnvr']
        row['image'] = 'Bmark.png'
        return row
    words = {'mnvr': HUD_BMARK_TEXT, 'brake': HUD_BRAKE_TEXT}
    parts = []
    for key in HUD_BMARK_ORDER:
        if words.get(key):
            parts.append({'text': str(words[key]), 'box': bool(HUD_BMARK_BOX), 'on': ['sig:' + key]})
    if not parts:
        parts = [{'text': str(HUD_BMARK_TEXT), 'box': bool(HUD_BMARK_BOX), 'on': ['sig:mnvr']}]
    row['parts'] = parts
    return row


def hud_row_cruise():
    """クルーズ表示: 枠付き CRUISE + 枠なしの値 (幅は '100%' 分を確保して右寄せ)"""
    return {'id': 'cruise', 'on': ['sig:cruise', 'sig:font_test'],
            'parts': [{'text': 'CRUISE', 'box': True},
                      {'text_fn': hud_text_cruise_power, 'reserve': '100%', 'align': 'right'}]}


HUD_CLOCK_ENABLED = True                   # [CONFIG] 通知の段に現在時刻 (PC の時計、時:分:秒) を出す。動画・CSV・ログと見比べる目印
HUD_CLOCK_FORMAT = '%H:%M:%S'              # [CONFIG] time.strftime の書式。Hornet は大文字・数字・':' '.' '-' は描ける
HUD_CLOCK_TENTHS = True                    # [CONFIG] (デバッグ用) 秒の後ろに 0.1 秒の桁を出す (動画と CSV を合わせるため)。
                                           #   文字が 1 秒に 10 回変わるので描き直しが 10 回/秒増える。普段使いでは False


def hud_text_clock(v):
    """現在時刻 (HUD_CLOCK_FORMAT)。秒が変わったときだけ文字が変わるので、描き直しは 1 秒に 1 回増えるだけ。"""
    now = time.time()
    t = time.strftime(HUD_CLOCK_FORMAT, time.localtime(now))
    if HUD_CLOCK_TENTHS:
        t += '.{}'.format(int((now % 1.0) * 10.0) % 10)
    return t


def hud_row_clock():
    """現在時刻の段 (いつも出す)。幅は '00:00:00' 分で固定。"""
    return {'id': 'clock', 'on': ['sig:always'],
            'parts': [{'text_fn': hud_text_clock, 'reserve': '00:00:00.0' if HUD_CLOCK_TENTHS else '00:00:00',
                       'align': 'left'}]}


def hud_rows_font_test():
    """フォント確認用の段 (HUD_FONT_TEST が True のときだけ出す)。"""
    on = ['sig:font_test']
    btn_h = int(round(HUD_NOTICE_ROW_HEIGHT_PX * 1.15))     # 記号は少し大きめ
    return [
        {'id': 'font_text', 'text': 'M 0.00  G 1.0', 'on': on},    # 枠なし文字 (今後使う予定)
        {'id': 'font_btn1', 'box': True, 'on': on, 'height': btn_h,
         'text': '{btn:A}{btn:B}{btn:X}{btn:Y}{btn:LB}{btn:RB}{btn:LT}{btn:RT}{btn:XBOX}{btn:MENU}{btn:VIEW}'},
        {'id': 'font_btn2', 'box': True, 'on': on, 'height': btn_h,
         'text': '{btn:DPAD}{btn:DPAD_UP}{btn:DPAD_RIGHT}{btn:DPAD_DOWN}{btn:DPAD_LEFT}'
                 '{btn:DPAD_UL}{btn:DPAD_UR}{btn:DPAD_DR}{btn:DPAD_DL}'},
        {'id': 'font_btn3', 'box': True, 'on': on, 'height': btn_h,
         'text': '{btn:STICK}{btn:STICK_UP}{btn:STICK_RIGHT}{btn:STICK_DOWN}{btn:STICK_LEFT}'
                 '{btn:STICK_UL}{btn:STICK_UR}{btn:STICK_DR}{btn:STICK_DL}{btn:LS}{btn:RS}',
         'color_rules': [{'when': ['sig:pov_mode'], 'color': HUD_COLOR_YELLOW}]},   # 十字キーモード中は黄色 (色ルールの確認)
    ]


# --- Q29-3 調査用: スティックと VirtualDPad の数値の段 (デバッグ版だけ) ---------------------
# 'text_fn' は values['dbg'] (Joystick._dpad_debug_values が作る辞書) を読む。Hornet は < > | # [ ] と小文字が無いので使わない。
DPAD_DEBUG_HUD = False                     # [CONFIG] 起動時に数値の段を出すか (P キー / コンフィグの DEBUG ▸ DPAD で出す / 隠す)。0.1.46 から既定は出さない
DPAD_DEBUG_HUD_HZ = 20.0                   # [CONFIG] 段の数字を書き換える回数 [回/秒]。多いほど細かいが HUD の描き直しが増える
DPAD_DEBUG_LOG = False                     # [CONFIG] VirtualDPad の方向が変わるたびに [DPAD] の1行をログ (コンソール + HUD) に出す (O キー / コマンド 'dpad_log')。0.1.46 から既定は出さない
_DPAD_DIR_NAMES = {5: 'N', 8: 'U', 9: 'UR', 6: 'R', 3: 'DR', 2: 'D', 1: 'DL', 4: 'L', 7: 'UL'}


def _dbg_f(v, fmt='{:+.2f}'):
    try:
        return fmt.format(float(v))
    except Exception:
        return '--'


def hud_text_dbg_ls(v):
    """左スティックの生の値 (rAxis[0])。R = 中心からの距離。"""
    d = v.get('dbg') or {}
    return 'LS X {} Y {} R {}'.format(_dbg_f(d.get('lx')), _dbg_f(d.get('ly')), _dbg_f(d.get('lr'), '{:.2f}'))


def hud_text_dbg_rs(v):
    """右スティックの生の値 (rAxis[0]。VirtualDPad に入る値)。A = 角度 (右 0、上 +90、左 180、下 -90)。"""
    d = v.get('dbg') or {}
    return 'RS X {} Y {} R {} A {}'.format(_dbg_f(d.get('rx')), _dbg_f(d.get('ry')), _dbg_f(d.get('rr'), '{:.2f}'),
                                          _dbg_f(d.get('ra'), '{:+04.0f}'))


def hud_text_dbg_avg(v):
    """VirtualDPad が判定に使う 3 回平均の距離と角度。E = いちばん近い区画の境目までの角度。"""
    d = v.get('dbg') or {}
    return 'AVG R {} A {} E {}'.format(_dbg_f(d.get('dist'), '{:.2f}'), _dbg_f(d.get('ang'), '{:+06.1f}'),
                                       _dbg_f(d.get('edge'), '{:04.1f}'))


def hud_text_dbg_dir(v):
    """判定結果。TH = 今使っているしきい値 (中立なら入る 0.60、方向中なら出る 0.45)。POV / BTN = 出力の方式。"""
    d = v.get('dbg') or {}
    di = d.get('dir', 5)
    return 'DIR {} {} TH {} {} {}'.format(di, _DPAD_DIR_NAMES.get(di, '-'), _dbg_f(d.get('th'), '{:.2f}'),
                                          d.get('mode', '-'), d.get('out', '-'))


def hud_text_dbg_chg(v):
    """方向が変わった回数 (中立を含む) と、今の方向になってからの時間 [ms]。"""
    d = v.get('dbg') or {}
    return 'CHG {:04d} MS {:05d}'.format(int(d.get('chg', 0)) % 10000, min(99999, int(d.get('ms', 0))))


def hud_rows_dpad_debug():
    """数値の段 (左寄せ、幅は最大の文字列で固定)。'sig:dpad_debug' の間だけ出す。"""
    on = ['sig:dpad_debug']
    return [
        {'id': 'dbg_ls', 'on': on, 'parts': [{'text_fn': hud_text_dbg_ls, 'reserve': 'LS X -0.00 Y -0.00 R 0.00', 'align': 'left'}]},
        {'id': 'dbg_rs', 'on': on, 'parts': [{'text_fn': hud_text_dbg_rs, 'reserve': 'RS X -0.00 Y -0.00 R 0.00 A -180', 'align': 'left'}]},
        {'id': 'dbg_avg', 'on': on, 'parts': [{'text_fn': hud_text_dbg_avg, 'reserve': 'AVG R 0.00 A -180.0 E 22.5', 'align': 'left'}]},
        {'id': 'dbg_dir', 'on': on, 'parts': [{'text_fn': hud_text_dbg_dir, 'reserve': 'DIR 5 UR TH 0.00 POV 31500', 'align': 'left'}]},
        {'id': 'dbg_chg', 'on': on, 'parts': [{'text_fn': hud_text_dbg_chg, 'reserve': 'CHG 0000 MS 00000', 'align': 'left'}]},
    ]


# --- (0.1.26) トリガーの区間の段: 左右のトリガーが今どの区間 (半押し / 引き切り) にいるかを出す ---------------
# 値は values['trg'] = {'left': (区間, 成り立っている操作), 'right': (...)} (Joystick.update が InputLayer から渡す)。
# 区間 = 'none' / 'half' / 'full'、操作 = None / 'half' / 'full'。成り立っている操作の側には '+' を付ける
# (例 'L HALF+ R FULL' = 左は半押しが成り立っている、右は引き切りの区間にいるが、ロックか割り当てが無くて何も出ていない)。
# id が 'dbg_' で始まるので、HUD の中心を決めるときには数えない (HUD_CENTER_CORE_SKIP)。
TRIGGER_HUD = True                         # [CONFIG] (0.1.26) トリガーが戻り (TRIGGER_RELEASE) より引かれている間、区間の段を出す
TRIGGER_HUD_HOLD_SEC = 0.5                 # [CONFIG] (0.1.26) 戻してから段を残す時間 [秒]
_TRG_ZONE_WORDS = {'none': '----', 'half': 'HALF', 'full': 'FULL'}


def hud_text_trigger(v):
    t = v.get('trg') or {}
    out = []
    for hand, mark in (('left', 'L'), ('right', 'R')):
        zone, fired = t.get(hand, ('none', None))
        out.append('{} {}{}'.format(mark, _TRG_ZONE_WORDS.get(zone, '----'), '+' if fired else ''))
    return ' '.join(out)


def hud_row_trigger():
    """(0.1.26) トリガーの区間の段。'sig:trigger_zone' (どちらかのトリガーが引かれている) の間だけ出す。"""
    return {'id': 'dbg_trg', 'on': ['sig:trigger_zone'], 'hold_sec': TRIGGER_HUD_HOLD_SEC,
            'parts': [{'text_fn': hud_text_trigger, 'reserve': 'L HALF+ R HALF+', 'align': 'left'}]}


# --- (0.1.31) パネルの段: 左右のパネルの今の階層と選んでいるスロットを出す (パネルのデバッグ用) -----------
PANEL_HUD = True                           # [CONFIG] (0.1.31) パネルが定義されているとき、パネルの段を出す


def hud_text_panel(v):
    p = v.get('pnl') or {}
    return 'L {}   R {}'.format(p.get('L', '-'), p.get('R', '-'))


def hud_row_panel():
    """(0.1.31) パネルの段。'sig:panel' (プロファイルに panels がある) の間だけ出す。"""
    return {'id': 'dbg_pnl', 'on': ['sig:panel'],
            'parts': [{'text_fn': hud_text_panel, 'reserve': 'L main/cruise sel 8   R main sel 8', 'align': 'left'}]}


def hud_text_config(v):
    return v.get('cfg') or ''


def hud_row_config():
    """(0.1.43) コンフィグの段。出入りの操作の間は進み具合 (黄色)、コンフィグ中は今の項目と値。
    (0.1.60) クロスヘアの下に置く (HUD_PART_POS_DEG['cfg'])。文字は段の真ん中にそろえる。コンフィグ中は頭の 'CONFIG' を外して
    幅を詰めた (ユーザー 2026-12-03: 場所でコンフィグ中だと分かる)。項目を選んでいないときだけ 'CONFIG' を出す。"""
    return {'id': 'cfg', 'on': ['sig:config', 'sig:config_gesture'],
            'color_rules': [{'when': ['sig:config_gesture'], 'color': HUD_COLOR_YELLOW}],
            'parts': [{'text_fn': hud_text_config, 'reserve': 'BRAKE SMOOTH 0.00S', 'align': 'center'}]}


HUD_FONT_TEST = True                       # [CONFIG] フォント確認用の段を HUD に置く (場所を取る)。0.1.46: 出すかは HUD_DEBUG_ROWS。
                                           #   False にすると段が無くなり、窓が縮んで十字とパネルの位置が動くので注意
HUD_DEBUG_ROWS = False                     # [CONFIG] (0.1.46) デバッグ用の段 (トリガーの区間 dbg_trg・パネルの階層 dbg_pnl・フォントの確かめ) を出す。
                                           #   出さないときも段の場所は取る (窓の大きさを変えない)。コマンド 'hud_debug_rows' / コンフィグの LOG ▸ HUD DBG で切り替え
def hud_build_notice_rows():
    """(0.1.61) 通知の段の並び (上から)。起動時の設定 (apply_startup_settings) で文字や出す段が変わったら作り直す。"""
    return [
        hud_row_bmark(),
        hud_row_cruise(),
    ] + hud_rows_indicators() + [          # 0.1.61: 自分で決める通知の段 (CRUISE のすぐ下)
        hud_row_config(),
    ] + ([hud_row_clock()] if HUD_CLOCK_ENABLED else []) + ([hud_row_trigger()] if TRIGGER_HUD else []) + ([hud_row_panel()] if PANEL_HUD else []) + hud_rows_dpad_debug() + (hud_rows_font_test() if HUD_FONT_TEST else [])   # 数値の段をアイコンの段より上に (DPAD2)


HUD_NOTICE_ROWS = hud_build_notice_rows()  # [CONFIG] 上から並べる順番 (中身は hud_build_notice_rows)

# --- 半透明の薄板 (HUD表示部分だけの裏に敷く。ゲーム画面は隠さない) -----------------------
HUD_PANEL_ENABLED = True                   # [CONFIG] 薄板を付けるか
HUD_PANEL_COLOR = (0, 0, 0)                # [CONFIG] 薄板の色 (黒〜灰色。黒以外だと縁の色がずれることがある)
HUD_PANEL_ALPHA = 0.35                     # [CONFIG] 薄板の濃さ 0.0(透明)〜1.0。0.2 では明るい景色で薄すぎたので、
                                           #   ログ (HUD_LOG_PANEL_ALPHA 0.45) とロゴ (HUD_SPLASH_PANEL_ALPHA 0.75) に寄せて 0.35
HUD_PANEL_MARGIN_PX = 3                    # [CONFIG] 表示部分の周囲に足す幅 [px]
HUD_PANEL_KNOCKOUT = True                  # [CONFIG] 線・文字の下だけ薄板をくり抜く (薄板の灰色と線の緑を混ぜない)。
                                           #   半透明の緑を灰色の上に重ねると、明るい景色の上で薄い灰緑になって読みにくいため。
                                           #   線・文字は景色の上に直接、薄板はその周りだけに見える。False = 前と同じ (上に重ねる)

# --- 奥行き表示 (視差) ―― 戦闘機のHUD / ホログラフィックサイトのような見え方 ------------------
# HUD_DEPTH_MODE で見せ方を選ぶ (3種類。実行中もコンソールの F キー / set_mode() で切り替えられる):
#   'fakefar' (通常・既定) HUD のオーバーレイを板の少し奥 (HUD_FAKEFAR_DIST_M) に置き、そこから 20m 先に見えるよう描き直す。
#             SteamVR 2.17 以降 + Quest などのストリーミングでは、オーバーレイの重なりが描画順の番号ではなく距離で決まる
#             (SteamVR の不具合)。本当に遠く置くと、それより手前の他のオーバーレイ (ゲームのメニュー画面など) に隠れる。
#             なので隠れない距離まで手前に置く。代わりに、頭を動かしたときの揺れが少し残る。
#   'far'     (最高の見え方) HUD を本当に HUD_DEPTH_DISTANCE_M 奥に置く。記号の位置は SteamVR が景色と同じように合わせるので
#             揺れない (SACC と同じ考え方)。他のオーバーレイに隠されない環境向け (直結のヘッドセット / SteamVR 2.16 以前)。
#   'plate'   (互換) 板に描く絵を毎フレーム描き直して、板の向こうにあるように見せる (最初の方式)。
#   'fakefar' と 'far' で描き直すのは「板(窓)から見える範囲の切り抜き」(SACC のステンシルの代わり) と、'fakefar' の位置合わせ。
#   板の位置には、デバッグ用の縦線だけの小さなオーバーレイを置く。
# 以下は 'plate' のときの説明 ('far' でも見え方は同じ):
#   ・上下左右: 頭を動かすと、奥にあるぶんだけ板の上でずれて見える (20m なら頭とほぼ一緒に動く = 照準器)
#   ・前後    : HUD_DEPTH_KEEP_SIZE = True なら、板に近づいても離れても見た目の大きさは変わらない
#   ・板(窓)の外へ出た部分は切れて見えない (窓の大きさは HUD_PLATE_SIZE_M / HUD_PLATE_MARGIN_PX)
# 基準の目の位置 = HUD_PLATE_POS + HUD_DEPTH_EYE_OFFSET (固定。起動のたびに変わらない)。
#   目がこの位置にあるとき、奥行きの値に関係なく絵は設計どおりの位置・大きさに見える。
#   None (既定) = シート座標の原点 (着座位置をリセットしたときの頭の位置)。HUD_PLATE_POS を動かしても自動で合う。
#   コンソールで Hキー → 今の頭の位置を表示してこのセッションだけ使う (固定するなら値を下に書く)
HUD_DEPTH_ENABLED = True                   # [CONFIG] False = 頭の位置を見ない (絵は板に固定)
HUD_DEPTH_MODE = 'fakefar'                 # [CONFIG] 'fakefar' (通常) / 'far' (最高の見え方。隠されない環境向け) / 'plate' (互換)
HUD_FAKEFAR_DIST_M = 0.56                  # [CONFIG] 'fakefar' のオーバーレイを板から何 m 奥に置くか。他のオーバーレイに隠れない範囲で大きいほど揺れが減る
                                           #   揺れの大きさ (plate = 100%): 0.57m ≒ 48% / 1.0m ≒ 34% / 2.0m ≒ 19% / far = 0%
                                           #   (起動時と切り替え時に、コンソールへ今の割合を表示する)
HUD_FAR_WINDOW_CLIP = True                 # [CONFIG] 'far' で板(窓)の形に切り抜くか。True (既定) = SACC のようにガラスの形で切り抜く
                                           #   (頭の位置は切り抜きにだけ使う。'far' では絵の拡大・ずらしはしない)。
                                           #   False = 切り抜かない (頭の位置を一切使わない。HUD は窓の外にも見える)
HUD_DEPTH_DISTANCE_M = 20.0                # [CONFIG] 奥行きの距離 [m] (板の面から奥へ)。HUD全体で1つ。0 = 板に貼り付き
HUD_DEPTH_KEEP_SIZE = True                 # [CONFIG] ('plate' のみ) True = 前後に動いても見た目の大きさ一定 / False = 近づくと大きく見える
                                           #          ('far' / 'fakefar' の虚像は空間に固定。20m 先なら前後に 20cm 動いても大きさは 1% しか変わらない)
HUD_DEPTH_EYE_OFFSET = None                # [CONFIG] 基準の目の位置 = HUD基準点から (右, 上, 手前) [m]。None = シート座標の原点
HUD_DEPTH_CLAMP_NEAR = False               # [CONFIG] 目が板を越えたとき (板を裏から見たとき):
                                           #   False = 'fakefar' / 'far' は HUD を消す (SACC と同じ)。'plate' は絵を止める
                                           #   True  = 'fakefar' / 'far' は前の絵のまま止める。'plate' は最小距離 15cm に押さえて計算を続ける
HUD_DEPTH_PREDICT_SEC = None               # [CONFIG] 頭の位置の先読み [秒]。None = 自動 (次に画面に出る瞬間の頭の位置を SteamVR に予測させる)
HUD_POSE_SOURCE = 'display'                # [CONFIG] HUD を描くときの頭の位置:
                                           #   'display' = (既定。'fakefar' / 'far' のとき) 'far' (本当に遠くに置く) と同じ見え方を目指す。
                                           #               ゲームの姿勢は使わず、画面の更新 (vsync) ごとに、SteamVR が画面を作る直前
                                           #               (次の vsync の HUD_DISPLAY_RENDER_LEAD_SEC 前) に、最新の頭の位置の予測で描く。
                                           #               ゲームの FPS に引っ張られない。'plate' では 'predict' と同じ
                                           #   'hybrid'  = (既定。'fakefar' / 'far' のとき) 2つの頭の位置を組み合わせる。
                                           #               SteamVR は、ゲームの画面は「ゲームが描いたときの頭の位置」のまま (向きだけ補正) 出すが、
                                           #               オーバーレイは画面を作るたびに「最新の頭の位置」で置き直す (ゲームより速い)。
                                           #               なので HUD の「見える方向」は今画面に出ているゲームのフレームの頭の位置から、
                                           #               「オーバーレイの上のどこに描くか」は最新の頭の位置 (予測) から計算し、
                                           #               画面の更新 (vsync) ごとに描き直す。FPS が低くても、ダッシュボードの下でも、
                                           #               HUD がゲームの画面 (コックピット) と同じように見える。'plate' では 'game' と同じ
                                           #   'game'    = ゲームがその画面を描いたときと同じ頭の位置 (SteamVR の GetLastPoses)。
                                           #               ゲームのフレームが変わるたびに描き直すので、ゲームの FPS が低くても
                                           #               HUD とコックピットがずれにくい (SACC のようにゲームの中で描いたのに近い)
                                           #   'predict' = 次に画面に出る瞬間の頭の位置を予測して、画面の更新ごとに描く (前回まで)
                                           #   'game' で姿勢が取れない・止まっているときは、自動で 'predict' を使う (コンソールに表示)
HUD_DISPLAY_CONTINUOUS = True              # [CONFIG] 'display' のとき: True = vsync を待たず HUD_DISPLAY_INTERVAL_SEC ごとに描いて渡し続ける
                                           #   (SteamVR がいつ画面を作っても、最大その間隔ぶんしか古くない絵が使われる。CPU の仕事は増える)
                                           #   False = vsync ごとに1回、次の vsync の HUD_DISPLAY_RENDER_LEAD_SEC 前に描く
HUD_DISPLAY_PREDICT_SEC = None             # [CONFIG] 描き続けるときの先読み [秒]。vsync には合わせず、常に「今からこの時間先」を予測する
                                           #   (vsync に合わせると、狙う時刻が vsync ごとに跳び、疑似 far の位置合わせが段差になって見えるため)。
                                           #   None = 自動 (1フレームの半分 + vsync から光るまで)。[ / ] キーの調整もこれに足される
HUD_DISPLAY_LATENCY_COMP = False           # [CONFIG] 描き続けるとき、「頭の位置を読んでから SteamVR に渡し終わるまで」の実際の時間を測り、
                                           #   そのぶん先読みを長くする。高負荷では遅れが大きくばらつき、先読みが伸びて揺れが増えたので既定は False。
                                           #   HUD_LATE_SHIFT が効いているときは使わない (遅れはずらしで直すため)
HUD_LATE_SHIFT = True                      # [CONFIG] 'fakefar' で描き続けるとき、GPU 待ちで絵が遅れても、絵を作ったときの頭の位置と最新の予測の差だけ
                                           #   遠いオーバーレイを上下左右にずらして合わせる (位置の変更だけなので GPU を使わず、ゲームの負荷に引っ張られない)。
                                           #   GPU を待つ間も約 1ms ごとにずらし直す。前後 (拡大縮小) は絵のまま。おかしければ False
HUD_LATE_SHIFT_WAIT_COPY = True            # [CONFIG] 新しい絵を渡したあと、SteamVR へのコピーが GPU で終わるまで、ずらしの基準を前の絵のままにする。
                                           #   (すぐ切り替えると、まだ前の絵が見えている間に新しい絵用のずらしになり、渡すたびに小さく跳ぶ。高負荷ほど目立つ)
HUD_LATE_SHIFT_SWITCH_VSYNC = 0            # [CONFIG] コピーが終わってから、さらに何回 vsync を待ってずらしの基準を切り替えるか (0/1/2/3)。
                                           #   SteamVR が新しい絵を使い始めるのが、コピー完了より遅いときに合わせる。
                                           #   Quest 3 + Virtual Desktop の実機では 0 が最も揺れにくい (3 は頭を止めた後ゆっくり戻る = 待ちすぎ)。
                                           #   実行中はコンソールの V キーで 0→1→2→3→0 と切り替えて揺れの少ない値を探す
HUD_LATE_SHIFT_VSYNC_TARGET = True         # [CONFIG] ずらしの頭の位置の予測を「SteamVR が次に合成する画面が光る時刻」に合わせる。
                                           #   位置 (ずらし) は毎フレーム SteamVR が最新の値を読むので、絵と違って vsync に合わせても段差にならない。
                                           #   False = 絵と同じ「常に一定時間先」。実行中はコンソールの T キーで切り替え
HUD_LATE_SHIFT_RUNNING_START_SEC = 0.003   # [CONFIG] SteamVR が vsync の何秒前に合成を始めるか (この時刻を過ぎたら、その次の画面を狙う)
HUD_LATE_SHIFT_MAX_M = 0.05                # [CONFIG] ずらす量の上限 [m] (予測が飛んだときに HUD が大きく跳ばないため)
HUD_FIXED_REF = False                      # [CONFIG] (検証用 0.1.13) True = 'fakefar' の絵を基準の目 E0 から見た形 (設計どおり) で描き、
                                           #   頭の動きはすべてずらしで直す (絵に頭の位置を焼き込まない)。B キーで切り替え。
                                           #   ずらし (HUD_LATE_SHIFT) が入のときだけ効く。窓の切り抜きも基準の目のまま (端が少しずれて見える)
HUD_FIXED_REF_SHIFT_MAX_M = 0.30           # [CONFIG] HUD_FIXED_REF のときのずらす量の上限 [m] (頭が基準の目から離れたぶんだけずらすので大きめ)
HUD_FIXED_REF_FOLLOW_Z = True              # [CONFIG] HUD_FIXED_REF のとき、頭の前後の動きに合わせてオーバーレイも前後に動かす
                                           #   (見た目の大きさが変わらない = 20m 先の物と同じ)。板より手前には出さない
HUD_DEBUG_CROSSHAIR = True                 # [CONFIG] (検証用 0.1.13) 'fakefar' / 'far' で、基準の目の真正面 (HUD の中心) に十字線を描く。U キーで切り替え
HUD_DEBUG_CROSSHAIR_AT = 'window'          # [CONFIG] 十字線の場所: 'window' (既定、0.1.18) = 窓 (板) の真ん中 / 'center' = HUD の中心 (ふだん見える部品のまとまりの真ん中。HUD_CENTER = 'low' なら下げた位置、
                                           #   'eye' なら目の真正面と同じ点) / 'eye' = 基準の目の真正面 (SACC の照準と同じ) /
                                           #   'plate' = HUD の基準点 (HUD_PLATE_POS。部品の並びの原点)
HUD_DEBUG_CROSSHAIR_COLOR = None           # [CONFIG] 十字線の色。None = HUD の文字と同じ色 (HUD_TEXT_COLOR)
HUD_DEBUG_CROSSHAIR_PX = 60                # [CONFIG] 十字線の腕の長さ [px] (HUD_RENDER_SCALE=1.0 のとき)
HUD_DEBUG_CROSSHAIR_WIDTH_PX = 3           # [CONFIG] 十字線の太さ [px] (同)
# --- HUD 揺れ調査用 (JIT1、デバッグ版だけ) ---
HUD_TEXTURE_FREEZE_HZ = 0.0                # [CONFIG] 0 = 通常。>0 = 'fakefar' の絵の描き直しをこの回数 [回/秒] までに絞る (ずらしはそのまま)。X キーで切り替え
HUD_TEXTURE_FREEZE_STEPS = [0.0, 240.0, 120.0, 80.0, 60.0, 40.0, 20.0, 10.0, 5.0, 1.0]   # [CONFIG] X キーで順に切り替える値
HUD_TEXTURE_FREEZE_SHIFT_MAX_M = 0.30      # [CONFIG] 絞っている間のずらす量の上限 [m] (絵が古いぶん、ずらす量が大きくなるため)
HUD_POSE_THREAD = False                    # [CONFIG] (検証用) 位置の計算を別スレッド ('hud_pose') で約 1ms ごとに回す。G キーで 切 → 姿勢だけ → 全部。
                                           #   False = 描く側で計算 (通常) / True ('姿勢だけ') = 頭の姿勢の予測だけ別スレッド /
                                           #   'full' ('全部') = 写し方 (視差・拡大縮小) とずらしも別スレッド。描く側は代入された値を読むだけ
HUD_POSE_THREAD_INTERVAL_SEC = 0.001       # [CONFIG] 別スレッドで計算する間隔 [秒]
HUD_POSE_THREAD_MAX_AGE_SEC = 0.02         # [CONFIG] これより古い計算結果は使わず、その場で読む (別スレッドが止まったときの保険)
HUD_JITTER_CSV_DIR = None                  # [CONFIG] 調査用 CSV を置くフォルダ。None = この .py と同じフォルダ。J キーで記録の開始 / 停止
HUD_JITTER_CSV_FLUSH_SEC = 0.5             # [CONFIG] CSV をファイルに書き出す間隔 [秒] (毎回書くと HUD の描画が遅れるため、ためてまとめて書く)
DEBUG_KEYS_ENABLED = False                 # [CONFIG] (0.1.45) コンソールのキー (下の DEBUG_KEYMAP) を使う。False = キーを押しても何もしない (誤爆を防ぐ)。
                                           #   users/vc_user.json の 'debug.keys' (コンフィグの LOG ▸ KEYS で変える) があれば、そちらが優先
DEBUG_KEYMAP = [                           # [CONFIG] コンソールのキー → デバッグコマンド (Joystick.debug_command の名前)。
    ('n', 'input_profile_next'),           #   (0.1.25) 入力の仮想化: 次のプロファイルに切り替える
    ('r', 'trigger_test'),                 #   (0.1.23) 入力の仮想化: トリガーの半押し・引き切りの確かめ ([TRG] のログ)
    ('i', 'bus_status'),                   #   (0.1.19) 入力の仮想化: 出力のバスの状態を 1 回表示
    ('h', 'hud_recenter'),                 #   大文字・小文字は区別しない。コマンドの一覧は Joystick.DEBUG_COMMANDS
    ('f', 'hud_cycle_mode'),
    ('s', 'hud_stats'),
    ('d', 'hud_diagnose'),
    ('v', 'hud_shift_switch_vsync'),
    ('t', 'hud_shift_vsync_target'),
    ('[', 'hud_predict_down'),
    (']', 'hud_predict_up'),
    ('\\', 'hud_predict_reset'),
    ('c', 'pivot_calibration'),
    ('l', 'hud_log_cycle'),
    ('p', 'dpad_debug'),                   # Q29-3 調査用 (デバッグ版だけ)
    ('o', 'dpad_log'),                     # Q29-3 調査用: [DPAD] の1行ログを出す / 止める
    ('k', 'hud_late_shift_toggle'),        # HUD 揺れ調査用 (JIT1)
    ('x', 'hud_texture_freeze'),           # HUD 揺れ調査用 (JIT1)
    ('j', 'hud_jitter_csv'),               # HUD 揺れ調査用 (JIT1)
    ('g', 'hud_pose_thread'),              # 検証用 (0.1.9)
    ('b', 'hud_fixed_ref'),                # 検証用 (0.1.13)
    ('u', 'hud_crosshair'),                # 検証用 (0.1.13)
    ('y', 'hud_center_toggle'),            # 0.1.14: HUD の中心 低い位置 ⇔ 目の真正面
    (',', 'hud_center_down'),              # 0.1.14: HUD を少し下へ (0.1.47 から users/vc_user.json に保存)
    ('.', 'hud_center_up'),                # 0.1.14: HUD を少し上へ (同上)
]
HUD_GFX_BACKEND = 'opengl'                 # [CONFIG] 描画の裏方。今は 'opengl' だけ (D3D11 は予定。HudGfx を継承して足す)
HUD_THREAD_HIGH_PRIORITY = True            # [CONFIG] HUD の描画スレッドの優先度を上げる (Windows)。ワールド読み込みなど CPU が重いときの遅れ・跳びを減らす。
                                           #   さらに Python のスレッド切り替え間隔を 1ms にする (既定 5ms)。操縦の反応がおかしければ False
HUD_DISPLAY_INTERVAL_SEC = 0.002           # [CONFIG] 描き続けるときの間隔 [秒]。操縦の反応が重くなったら 0.003～0.004 に
HUD_OUTPUT_DOUBLE_BUFFER = True            # [CONFIG] 出力テクスチャを2枚にして交互に描いて渡す (SteamVR が読んでいる最中に描き換えないため)。
                                           #   GL エラーが出る・表示がおかしいときは False
HUD_DISPLAY_RENDER_LEAD_SEC = 0.004        # [CONFIG] 'display' のとき、次の vsync の何秒前に描くか。小さいほど新しい姿勢で描けるが、
                                           #   描画が間に合わないと1つ前の絵が出る (統計の「vsync 直前」が増えたら大きくする)。0.003～0.006
HUD_GAME_POSE_POLL_SEC = 0.002             # [CONFIG] 'game' のとき、ゲームの新しいフレームを確かめる間隔 [秒]
HUD_GAME_SYNC = True                       # [CONFIG] 'game' のとき、HUD を「そのゲームのフレームが画面に出るのと同じ vsync」に出す。
                                           #   HUD はすぐ描いておき、SteamVR に渡すのを、ゲームのフレームが出る直前の vsync の後まで待つ。
                                           #   (すぐ渡すと、まだ前のゲームの画面と一緒に出てしまうことがあり、それが揺れになる)
HUD_GAME_SYNC_DELAY_VSYNC = None           # [CONFIG] 待つ vsync の数。None = 自動 (ゲームの FPS から決める) / 0 = 待たない / 1, 2 ... = 手動
                                           #   自動で揺れが残るとき、統計の「待った vsync」を見て 1 か 2 を試す
HUD_GAME_SYNC_AFTER_VSYNC_SEC = 0.001      # [CONFIG] vsync の何秒後に渡すか
HUD_GAME_SYNC_RENDER_MARGIN_SEC = 0.002    # [CONFIG] 自動のとき: ゲームの1フレームの時間からこれを引いて、画面に出る vsync を見積もる
HUD_STATS_SEC = 0.0                        # [CONFIG] 描き直しが間に合っているかの統計を、この秒数ごとにコンソールへ表示。0 = 表示しない
                                           #          (実行中はコンソールの S キーで 5 秒ごとの表示を入/切できる)
HUD_STATS_LATE_MARGIN_SEC = 0.003          # [CONFIG] 統計: HUD を渡したのが次の vsync のこの秒数前より後なら「ぎりぎり」と数える
HUD_GAME_POSE_STALE_SEC = 2.0              # [CONFIG] ゲームの姿勢がこの秒数変わらなければ、ゲームがないとみなして予測に切り替える
HUD_DEPTH_PREDICT_EXTRA_SEC = 0.012        # [CONFIG] 自動の先読みに足す秒数。頭を振ると HUD が遅れてついて来るなら 0.011 (1フレーム) ずつ増やす。
                                           #          (Quest 3 + Virtual Desktop の実機で 0.012 に決めた。[ / ] キーで調整できる)
                                           #          逆に先へ行きすぎて揺れるなら減らす (マイナスも可)

# --- 左右の目で別々の絵 (立体視) ----------------------------------------------------------
# 左目用・右目用の絵を横に並べた1枚のテクスチャを作り、SteamVR に「左半分を左目、右半分を右目」で表示させる
# (オーバーレイの SideBySide_Parallel)。これで目の寄り具合も HUD_DEPTH_DISTANCE_M の距離に合い、本当に遠くに見える。
HUD_STEREO = True                          # [CONFIG] False = 両目に同じ絵 (以前の表示)
HUD_STEREO_IPD_M = None                    # [CONFIG] 目の間隔 [m]。None = SteamVR から取得 (取れなければ 0.063)
HUD_STEREO_SWAP = False                    # [CONFIG] 奥ではなく手前に飛び出して見える (左右が逆) なら True
HUD_STEREO_TEXEL_ASPECT = None             # [CONFIG] 立体視にしたとき HUD の縦横比がおかしい (縦につぶれる/伸びる) なら 2.0 か 0.5 を試す

# --- にじみ (発光・ぼかし) ―― くっきりしすぎを和らげ、光って見せる ----------------------------
HUD_GLOW_RADIUS_PX = 5.0                   # [CONFIG] (AC風テスト。元は 3.0) 周りににじむ光の広がり [px]。0 = なし
HUD_GLOW_STRENGTH = 0.35                   # [CONFIG] (AC風テスト。元は 0.5) にじむ光の濃さ 0.0～1.0
HUD_SOFTEN_PX = 0.3                        # [CONFIG] (AC風テスト。元は 0.6) 線そのもののぼかし [px]。0 = くっきり (0.5～1.0 がおすすめ)

# --- 操作インジゲータの細かい設定 ----------------------------------------------------
HUD_FRAME_FILES = ('input_hud_mint.png', 'input_hud.png', 'throttle_box.png')   # [CONFIG] ゲージ+ボックスの一体画像 (先に見つかったもの)
HUD_YAWLINE_FILE = 'yawline_mint.png'      # [CONFIG] (AC風テスト。元は 'yawline.png'。make_mint_png.py で作る)
HUD_CROSS_FILE = 'cross_mint.png'          # [CONFIG] (AC風テスト。元は 'cross.png')
HUD_POV_FILE = 'cross_pov_aa_mint.png'     # [CONFIG] 十字キーモードのアイコン (AC風。ほかの HUD の色に合わせたミント版。元は 'cross_pov_aa.png')
HUD_BAR_MARGIN_TOP = 4                     # [CONFIG] バーと枠線の内側とのすき間 (上) [px]
HUD_BAR_MARGIN_BOTTOM = 4                  # [CONFIG] 同 (下) [px]
HUD_BAR_MARGIN_X = 4                       # [CONFIG] 同 (左右) [px]
HUD_EDGE_INSET_PX = None                   # [CONFIG] 十字/yaw線の中心が届く位置。None = ボックス枠線の中央
HUD_POV_ICON_SIZE = None                   # [CONFIG] 十字キーアイコンの大きさ [px]。None = ゲージ上端までの空きに収まる最大
HUD_POV_ICON_FALLBACK = 48                 # [CONFIG] 自動で決められないときの大きさ [px]
HUD_POV_GAP = 4                            # [CONFIG] アイコンとボックス上端の間隔 [px]
HUD_PITCH_SIGN = -1.0                      # [CONFIG] 動きが逆なら符号を反転
HUD_ROLL_SIGN = 1.0                        # [CONFIG]
HUD_YAW_SIGN = 1.0                         # [CONFIG]
JOY_LOG_CSV = None                  # 例: 'joy_log.csv' を指定すると、出力値を60Hzで記録 (ゲーム画面との比較用)

# ==============================================================================
# [CONFIG] スロットル・アクセラレータ・リミッター (メインスロットル throttle_z 専用)
# ==============================================================================
# 前へ押していくと THROTTLE_ACCEL_LIMIT_RATIO の位置で一度止まる。そこから勢いよく押し込むと(速度が閾値以上)
# 止まらずにそのまま手の位置どおり進み、制限値以下(緑の領域)に戻るまでは自由に上下できる。超えている間はバーが黄色になる。
THROTTLE_ACCELERATOR_LIMITTER = True   # [CONFIG] リミッターを使うか
THROTTLE_ACCEL_LIMIT_RATIO = 0.8       # [CONFIG] 止める高さの割合 (約80%)
THROTTLE_ACCEL_THRESHOLD = 0.018       # [CONFIG] 100%へ突破するのに必要な押し込みの速さ (1フレームあたりの移動量[m]×感度)。
                                       #   (0.1.47) プロファイルの settings 'throttle.accel_threshold' が優先 (VC コンソールのプロファイルのタブで変えられる。
                                       #   コンフィグメニューは THROTTLE の 2〜7 が埋まっているので入れていない)

# 【将来の作業用準備】クルーズモード (指定スロットルに固定し、前後させても戻すモード)
# オンの間はリミッターが干渉しない。
CRUISE_MODE_ENABLED = True             # [CONFIG] (0.1.42) クルーズを使う (False = パネルの CRUISE の項目を実行しても入らない)。0.1.41 までは予約 (False)
CRUISE_MODE_Power = None               # [CONFIG] (0.1.42) クルーズで保つスロットルの値 0〜1 を固定する。None = 入ったときのスロットルの値 (センターなら 0.5)
# ※ スロットルの値に関わらず 50% のクルーズにする「センタークルーズ」のフラグは、仮想ボタンで代用できるかもしれない


# ==============================================================================
# HUD の文字 ― フォント読込と文字アイテム (ユーザーが編集する設定)
# ==============================================================================
# フォントはインストール不要。media/hotas_sacc/ (無ければ media/) のファイルを直接読み込む。
# ファイル名のリストにすると、先に見つかったものを使う。探す場所は media/hotas_sacc/ → media/ → Windows のフォントの場所。
# フルパスで書いてもよい。
HUD_FONT_FILES = {                         # [CONFIG]
    'hornet': 'HornetDisplay-Regular.ttf',
    'hornet_bold': 'HornetDisplay-Bold.ttf',
    'gamepad': 'gamepad_xboxone.otf',        # ボタン記号用フォント
    'jp': ['BIZ-UDGothicB.ttc', 'BIZ-UDGothicR.ttc', 'YuGothB.ttc', 'meiryob.ttc', 'meiryo.ttc', 'msgothic.ttc'],   # デバッグログの日本語用
}
HUD_TEXT_FONT = 'hornet_bold'              # [CONFIG] HUD の文字の標準フォント ('font' を書かない段・部品はこれ)。細い方は 'hornet'
HUD_TEXT_BOLDEN_PX = 0.0                   # [CONFIG] 文字をさらに太らせる幅 [px] (縁取りで太らせる)。0 = フォントのまま / 1.0～2.0 で太字よりさらに太く
                                           #          ボタン記号 (gamepad フォント) には効かない

# 仮想ボタン表記: 文字中の {btn:名前} を gamepad フォントの1文字に置き換えて描く。
# 名前 → gamepad フォント内の文字。コードは font_dump.py で作る一覧画像を見て決める。
# 例: HUD_BUTTON_GLYPHS = {'A': u'', 'B': u''}
# 未登録の名前は "[名前]" と普通の文字で描く。ゲームごとに表記を変えたいときはここを書き換える。
# gamepad_xboxone.otf の文字コード (ユーザー提供の一覧画像より)。名前は自由に足してよい。
# 十字キー/スティックの向きはキーボード配置 (QWE/ASD/ZXC, テンキー 789/456/123) になっている。
HUD_BUTTON_GLYPHS = {                      # [CONFIG]
    'A': u'\x61', 'B': u'\x62', 'X': u'\x78', 'Y': u'\x79',
    'LB': u'\x5b', 'RB': u'\x5d', 'LT': u'\x7b', 'RT': u'\x7d',
    'XBOX': u'\x67', 'MENU': u'\x6d', 'VIEW': u'\x76',
    'LS': u'\x3c', 'RS': u'\x3e',                     # スティック押し込み (L / R の印)
    # スティックの倒れ方 (テンキーの並び: 8=上, 2=下, 4=左, 6=右, 5=中立)
    'STICK': u'\x35', 'STICK_UP': u'\x38', 'STICK_DOWN': u'\x32', 'STICK_LEFT': u'\x34', 'STICK_RIGHT': u'\x36',
    'STICK_UL': u'\x37', 'STICK_UR': u'\x39', 'STICK_DL': u'\x31', 'STICK_DR': u'\x33',
    # 十字キー (キーボード配置: W=上, X=下, A=左, D=右, S=何も押していない) ※向きは画像からの推定。違えば入れ替える
    'DPAD': u'\x53', 'DPAD_UP': u'\x57', 'DPAD_DOWN': u'\x58', 'DPAD_LEFT': u'\x41', 'DPAD_RIGHT': u'\x44',
    'DPAD_UL': u'\x51', 'DPAD_UR': u'\x45', 'DPAD_DL': u'\x5a', 'DPAD_DR': u'\x43',
}

HUD_GLYPH_TOKEN_RE = r'(\{[Bb][Tt][Nn]:[^}]*\}|\{[A-Za-z_]+\})'   # (0.1.46) 印の書き方: {btn:A} (前から) と {A} (短い書き方)


def hud_glyph_token_name(part):
    """(0.1.46) '{btn:A}' / '{A}' なら印の名前 ('A'、大文字にする)、印の書き方でなければ None。
    短い書き方 {A} は HUD_BUTTON_GLYPHS にある名前だけを印とみなす (知らない {FOO} は普通の文字)。"""
    m = re.match(r'^\{[Bb][Tt][Nn]:([^}]*)\}$', part)
    if m:
        return m.group(1).strip().upper()
    m = re.match(r'^\{([A-Za-z_]+)\}$', part)
    if m and m.group(1).upper() in HUD_BUTTON_GLYPHS:
        return m.group(1).upper()
    return None


# HUD に出す文字。pos = 固まりの中心からの (右, 上) メートル、文字の中心がそこに来る。
# 例:
# HUD_TEXT_ITEMS = [
#     {'text': 'HUD', 'font': 'hornet_bold', 'size': 18, 'pos': (0.0, 0.07)},
#     {'text': 'BRAKE {btn:B}', 'font': 'hornet_bold', 'size': 14, 'pos': (0.12, 0.0),
#      'color': (206, 206, 39, 255), 'btn_scale': 1.2},
# ]
HUD_TEXT_ITEMS = []                        # [CONFIG]
HUD_TEXT_COLOR = (130, 255, 180, 255)       # [CONFIG] (AC風テスト。元は (0, 255, 42, 255))


def _text_size(font, text):
    """文字列の大きさ (描画原点(0,0)から右下まで)。Pillow の版による API の違いを吸収。"""
    if not text:
        return 0, 0
    if hasattr(font, 'getbbox'):
        l, t, r, b = font.getbbox(text)
        return int(r), int(b)
    return font.getsize(text)


class HudFonts:
    BOX_LINE = 1.0 / 14.0     # 枠線の太さ (文字の高さに対する割合)
    BOX_PAD = 0.22            # 文字と枠のすき間 (同)
    BOX_HEIGHT_RATIO = 1.0 + 2.0 * (BOX_PAD + BOX_LINE)   # 枠全体の高さ / 文字の高さ
    def __init__(self):
        this_dir = os.path.abspath(os.path.dirname(__file__))
        self._dirs = [os.path.join(this_dir, 'media', 'hotas_sacc'), os.path.join(this_dir, 'media'),
                      os.path.join(os.environ.get('WINDIR', 'C:\\Windows'), 'Fonts')]
        self._cache = {}
        self.missing = set()
        self._glyph_fonts = set()    # ボタン記号のフォント (太らせない)
        self._cw = {}                # (フォント, 文字) -> 幅 [px] (ログの折り返し用)

    def _find(self, filename):
        """filename はファイル名かフルパス、またはそのリスト (先に見つかったもの)。"""
        names = filename if isinstance(filename, (list, tuple)) else [filename]
        for n in names:
            if os.path.isabs(n) and os.path.exists(n):
                return n
            for d in self._dirs:
                p = os.path.join(d, n)
                if os.path.exists(p):
                    return p
        return None

    def get(self, name, size):
        size = max(1, int(round(size)))
        key = (name, size)
        if key in self._cache:
            return self._cache[key]
        font = None
        path = self._find(HUD_FONT_FILES.get(name, name))
        if path is not None:
            try:
                font = ImageFont.truetype(path, size)
            except Exception as e:
                print("[HUD Warning] font {} could not be loaded: {}".format(path, e))
        if font is None:
            if name not in self.missing:
                print("[HUD Warning] font '{}' not found; using the default font".format(name))
            self.missing.add(name)
            font = ImageFont.load_default()
        self._cache[key] = font
        if name == 'gamepad':
            self._glyph_fonts.add(id(font))
        return font

    def _runs(self, item):
        """文字列を (文字列, フォント) の並びにする。{btn:名前} は gamepad フォントの記号。"""
        size = item.get('size', 16)
        base_font = self.get(item.get('font', HUD_TEXT_FONT), size)
        btn_font = self.get('gamepad', size * item.get('btn_scale', 1.0))
        runs = []
        for part in re.split(HUD_GLYPH_TOKEN_RE, str(item.get('text', ''))):
            if not part:
                continue
            name = hud_glyph_token_name(part)
            if name is None:
                runs.append((part, base_font))
                continue
            glyph = HUD_BUTTON_GLYPHS.get(name)
            if glyph:
                runs.append((glyph, btn_font))
            elif part[:5].lower() == '{btn:':
                runs.append(('[' + name + ']', base_font))
            else:
                runs.append((part, base_font))          # 0.1.46: {名前} の短い書き方で、知らない名前はそのままの文字
        return runs

    def render(self, item):
        """
        文字アイテム(dict)を RGBA 画像にして返す。{btn:名前} は gamepad フォントの記号にする。
        item['box'] = True なら全体を □ の枠で囲む。
        """
        color = tuple(item.get('color', HUD_TEXT_COLOR))
        runs = item['_runs'] if '_runs' in item else self._runs(item)
        if item.get('box'):
            return self._render_boxed(runs, color)
        sizes = [_text_size(f, t) for t, f in runs]
        sw = int(round(max(0.0, float(HUD_TEXT_BOLDEN_PX)) * hud_ss()))     # 太らせる幅 (内部の細かさに合わせる)
        w = max(1, sum(s[0] for s in sizes)) + 2 * sw
        h = max([s[1] for s in sizes] + [1]) + 2 * sw
        img = Image.new('RGBA', (w, h), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        x = sw
        for (t, f), (tw, th) in zip(runs, sizes):
            pos = (x, (h - th) // 2)
            if sw > 0 and id(f) not in self._glyph_fonts:
                try:
                    d.text(pos, t, font=f, fill=color, stroke_width=sw, stroke_fill=color)   # Pillow 6.2 以降
                except TypeError:
                    for ox in range(-sw, sw + 1):                                              # 古い Pillow: ずらして重ね描き
                        for oy in range(-sw, sw + 1):
                            d.text((pos[0] + ox, pos[1] + oy), t, font=f, fill=color)
            else:
                d.text(pos, t, font=f, fill=color)
            x += tw
        bbox = img.getchannel('A').getbbox()          # 上下の空白を切る (高さをそろえやすくする)
        if bbox is not None:
            img = img.crop((0, bbox[1], w, bbox[3]))
        return img

    def _render_boxed(self, runs, color):
        """段(単語)全体を □ の枠で囲む。枠の太さと余白は文字の高さに合わせる。"""
        inner = self.render({'_runs': runs, 'color': color})
        h = inner.height
        lw = max(2, int(round(h * self.BOX_LINE)))     # 枠線の太さ
        pad = max(3, int(round(h * self.BOX_PAD)))     # 文字と枠のすき間
        w2, h2 = inner.width + 2 * (pad + lw), h + 2 * (pad + lw)
        img = Image.new('RGBA', (w2, h2), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        for k in range(lw):
            d.rectangle([k, k, w2 - 1 - k, h2 - 1 - k], outline=color)
        img.alpha_composite(inner, dest=(pad + lw, pad + lw))
        return img

    # ---- デバッグログの1行 (英数字 = HUD_LOG_FONT、それ以外 = HUD_LOG_FONT_JP。高さと文字の並ぶ線をそろえる) ----
    def has_glyph(self, font, ch):
        """フォントにその文字の形があるか (Hornet は '[' ']' などが空白になる)。"""
        if ch == ' ':
            return True
        key = (id(font), ch, 'g')
        r = self._cw.get(key)
        if r is None:
            try:
                r = font.getmask(ch).getbbox() is not None
            except Exception:
                r = False
            self._cw[key] = r
        return r

    def font_for_char(self, ch, size):
        """ログの1文字に使うフォント: 英数字のフォントに形があればそれ、無ければ日本語のフォント。"""
        base = self.get(HUD_LOG_FONT, size)
        if ord(ch) < 128 and self.has_glyph(base, ch):
            return base
        return self.get(HUD_LOG_FONT_JP, size * float(HUD_LOG_JP_SCALE))

    def line_runs(self, text, size):
        """文字列を (文字列, フォント) の並びにする (font_for_char で文字ごとに選ぶ)。"""
        runs = []
        for ch in text:
            f = self.font_for_char(ch, size)
            if runs and runs[-1][1] is f:
                runs[-1][0] += ch
            else:
                runs.append([ch, f])
        return [(t, f) for t, f in runs]

    @staticmethod
    def _advance(font, text):
        if hasattr(font, 'getlength'):
            return float(font.getlength(text))
        return float(font.getsize(text)[0])

    def char_width(self, ch, size):
        f = self.font_for_char(ch, size)
        key = (id(f), ch)
        w = self._cw.get(key)
        if w is None:
            try:
                w = self._advance(f, ch)
            except Exception:
                w = float(size) * 0.6
            if len(self._cw) > 4096:
                self._cw.clear()
            self._cw[key] = w
        return w

    def wrap_line(self, text, size, width, max_lines):
        """幅 width [px] に収まるよう折り返した行のリスト。max_lines を超えたら最後の行を '...' で切る。"""
        out = []
        cur = []
        cw = 0.0
        for ch in text:
            w = self.char_width(ch, size)
            if cur and cw + w > width:
                sp = -1
                for k in range(len(cur) - 1, 0, -1):         # なるべく空白で切る
                    if cur[k] == ' ':
                        sp = k
                        break
                if sp > 0 and sp >= len(cur) // 3:
                    out.append(''.join(cur[:sp]).rstrip())
                    cur = cur[sp + 1:]
                else:
                    out.append(''.join(cur))
                    cur = []
                cw = sum(self.char_width(c, size) for c in cur)
                if len(out) > max_lines:
                    break
            cur.append(ch)
            cw += w
        if cur and len(out) <= max_lines:
            out.append(''.join(cur))
        out = out or ['']
        if len(out) > max_lines:
            out = out[:max_lines]
            last = out[-1]
            dots = '...'
            limit = width - sum(self.char_width(c, size) for c in dots)
            while last and sum(self.char_width(c, size) for c in last) > limit:
                last = last[:-1]
            out[-1] = last.rstrip() + dots
        return out

    def render_line(self, text, color, size, height):
        """1行を、高さ height [px] の画像にする (英数字と日本語の、文字の並ぶ線をそろえる)。"""
        runs = self.line_runs(text, size)
        base = self.get(HUD_LOG_FONT, size)

        def metrics(f):
            try:
                a, d = f.getmetrics()
                return int(a), int(d)
            except Exception:
                return int(size), 0
        ab, db = metrics(base)
        baseline = (height - (ab + db)) // 2 + ab
        widths = []
        for t, f in runs:
            try:
                widths.append(int(math.ceil(self._advance(f, t))))
            except Exception:
                widths.append(int(size * 0.6 * len(t)))
        img = Image.new('RGBA', (max(1, sum(widths) + 2), int(height)), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        x = 0
        for (t, f), w in zip(runs, widths):
            d.text((int(x), int(baseline - metrics(f)[0])), t, font=f, fill=tuple(color))
            x += w
        return img


# ==============================================================================
# デバッグログ ― print した文字を HUD にも出す (コンソールの表示はそのまま)
#   HUD_LOG (HudLog) に行をためる。どのスレッドから足してもよい (ロック付き)。
#   HUD_LOG_CAPTURE_PRINT が True なら sys.stdout を _HudLogTee に差し替え、print を全部コンソール + HUD_LOG に送る。
#   HUD は描画スレッドで HUD_LOG.recent() を読み、操作インジゲータの上の 'log' 層に描く (HudPlateOverlay._log_key)。
# ==============================================================================
class HudLog(object):
    """デバッグログの行をためる (描画を知らない)。行 = (通し番号, 足した時刻, 文字)。表示の大きさ (mode) もここで持つ。"""
    MODES = ('normal', 'large', 'hidden')     # L キー (cycle) はこの順

    def __init__(self, maxlen=200):
        self._lock = threading.Lock()
        self._lines = deque(maxlen=maxlen)
        self.serial = 0
        m = str(HUD_LOG_START_MODE)
        self.mode = m if m in self.MODES else 'normal'     # 'normal' / 'large' / 'hidden'
        self._shown = self.mode if self.mode != 'hidden' else 'normal'   # 隠す前の表示 (toggle で戻す)

    def push(self, text):
        text = str(text).replace('\t', '    ').rstrip()
        if HUD_LOG_SHORTEN:
            text = _hud_log_shorten(text)
        if not text.strip():
            return
        with self._lock:
            self.serial += 1
            self._lines.append((self.serial, time.time(), text))

    def recent(self, now, count, hold_sec):
        """新しい方から最大 count 個 (古い順に並べて返す)。hold_sec を過ぎたものは出さない (0/None = ずっと)。"""
        out = []
        with self._lock:
            for serial, t, text in reversed(self._lines):
                if len(out) >= count:
                    break
                if hold_sec and now - t > hold_sec:
                    break
                out.append((serial, text))
        out.reverse()
        return out

    def clear(self):
        with self._lock:
            self._lines.clear()

    @property
    def visible(self):
        return self.mode != 'hidden'

    @visible.setter
    def visible(self, on):
        if on:
            self.mode = self._shown
        elif self.mode != 'hidden':
            self._shown = self.mode
            self.mode = 'hidden'

    def toggle(self):
        """隠す / 出す (出すときは隠す前の大きさ)。"""
        self.visible = not self.visible
        return self.visible

    def cycle(self):
        """普通 → 大きく → 隠す → 普通。新しい mode を返す。"""
        self.mode = self.MODES[(self.MODES.index(self.mode) + 1) % len(self.MODES)]
        if self.mode != 'hidden':
            self._shown = self.mode
        return self.mode


def _hud_log_shorten(text):
    """HUD 用に短くする (0.1.13): 括弧 () （） の中を省き、続く空白を1つにする。行頭の [HUD] などの見出しは残る。"""
    out = []
    depth = 0
    for ch in text:
        if ch in '(（':
            depth += 1
            continue
        if ch in ')）' and depth > 0:
            depth -= 1
            continue
        if depth == 0:
            out.append(ch)
    r = ' '.join(''.join(out).split())
    return r if r else text


HUD_LOG = HudLog()


class _HudLogTee(object):
    """sys.stdout / sys.stderr の代わり。元の出力 (コンソール) に書き、1行ごとに HUD_LOG にも足す。"""

    def __init__(self, stream, log):
        self._stream = stream
        self._log = log
        self._buf = ''
        self._buf_lock = threading.Lock()

    def write(self, s):
        n = len(s)
        if self._stream is not None:
            r = self._stream.write(s)
            n = r if r is not None else n
        try:
            with self._buf_lock:
                self._buf += s
                lines = self._buf.split('\n')
                self._buf = lines.pop()
            for line in lines:
                self._log.push(line.split('\r')[-1])        # '\r' で書き直す行は最後の部分だけ
        except Exception:
            pass
        return n

    def flush(self):
        if self._stream is not None:
            self._stream.flush()

    def __getattr__(self, name):
        return getattr(self._stream, name)


def hud_log_install():
    """print を HUD にも送るようにする (HUD_LOG_CAPTURE_PRINT / HUD_LOG_CAPTURE_STDERR)。何度呼んでも1回だけ。"""
    import sys
    if not HUD_LOG_ENABLED:
        return
    if HUD_LOG_CAPTURE_PRINT and not isinstance(sys.stdout, _HudLogTee):
        sys.stdout = _HudLogTee(sys.stdout, HUD_LOG)
    if HUD_LOG_CAPTURE_STDERR and not isinstance(sys.stderr, _HudLogTee):
        sys.stderr = _HudLogTee(sys.stderr, HUD_LOG)


def hud_log(*args):
    """コンソールと HUD の両方に出す (print と同じ書き方)。print を HUD に送っていないときも HUD に出る。"""
    import sys
    text = ' '.join(str(a) for a in args)
    if isinstance(sys.stdout, _HudLogTee):
        print(text)
    else:
        print(text)
        HUD_LOG.push(text)


hud_log_install()


# --- (0.1.42) ログのファイルと VC コンソール --------------------------------------------------------------
# コンソールに出た行を 1 行ずつ VC_LOG_FILE にも書く。PC の画面の窓 VC コンソール (vc_gui.py、別のプロセス) がこれを読んで出す。
# 起動のたびに空から書き、VC_LOG_FILE_MAX_BYTES を超えたら空にし直す。書けなくなったら黙って止める (操作には影響させない)。
VC_LOG_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'media', 'vc_log.txt')   # [CONFIG] (0.1.42) ログを書くファイル。None = 書かない
VC_LOG_FILE_MAX_BYTES = 8 * 1024 * 1024    # [CONFIG] (0.1.42) この大きさを超えたら空にし直す [バイト]
VC_GUI_AUTOSTART = True                    # [CONFIG] (0.1.42) Joystick を作るときに VC コンソール (vc_gui.py) を別のプロセスで開く。
                                           #   False = 開かない (手で開くときは steam_vr_wheel の 1 つ上のフォルダで python -m steam_vr_wheel.vc_gui)


class _VcLogFile(object):
    """(0.1.42) VC_LOG_FILE に、出来上がった行だけを書く (読む側が途中の行を見ないように)。stdout と stderr で共有する。"""

    def __init__(self, path):
        self._lock = threading.Lock()
        self._path = path
        self._f = None
        self._bytes = 0
        try:
            self._f = open(path, 'w', encoding='utf-8', newline='\n')
        except Exception:
            self._f = None

    def write_line(self, line):
        if self._f is None:
            return
        try:
            with self._lock:
                data = line + '\n'
                self._bytes += len(data.encode('utf-8', 'replace'))
                if self._bytes > VC_LOG_FILE_MAX_BYTES:
                    self._f.seek(0)
                    self._f.truncate()
                    self._bytes = len(data.encode('utf-8', 'replace'))
                self._f.write(data)
                self._f.flush()
        except Exception:
            self._f = None


class _VcLogTee(object):
    """(0.1.42) sys.stdout / sys.stderr の外側に付ける。元の出力に書き、1 行できるたびに _VcLogFile に渡す。"""

    def __init__(self, stream, logfile):
        self._stream = stream
        self._file = logfile
        self._buf = ''
        self._buf_lock = threading.Lock()

    def write(self, s):
        r = self._stream.write(s) if self._stream is not None else None
        try:
            with self._buf_lock:
                self._buf += s
                lines = self._buf.split('\n')
                self._buf = lines.pop()
            for line in lines:
                self._file.write_line(line.split('\r')[-1])
        except Exception:
            pass
        return r if r is not None else len(s)

    def flush(self):
        if self._stream is not None:
            self._stream.flush()

    def __getattr__(self, name):
        return getattr(self._stream, name)


def vc_log_install():
    """(0.1.42) ログのファイルを付ける。何度呼んでも 1 回だけ。"""
    import sys
    if not VC_LOG_FILE or isinstance(sys.stdout, _VcLogTee):
        return
    logfile = _VcLogFile(VC_LOG_FILE)
    sys.stdout = _VcLogTee(sys.stdout, logfile)
    sys.stderr = _VcLogTee(sys.stderr, logfile)


vc_log_install()


# --- (0.1.44) VC コンソールとのつなぎ -----------------------------------------------------------------------
# ファイル 3 つ (どれも media/ の中。git には入れない):
#   VC_STATUS_FILE     本体が書く。JSON 1 つ: {"format": "vc-status", "pid", "app_version", "profile_file", "profile_name",
#                      "profiles": [ファイル名...], "config_mode", "console_hidden", "time"}。変わったときと VC_STATUS_EVERY_SEC ごと。
#   VC_CMD_FILE        VC コンソールが 1 行に 1 つの JSON を書き足す。本体は起動時に空にし、読んだところから先を読む。
#                      {"cmd": "profile_load", "file": "x.json"} / {"cmd": "profile_reload"} / {"cmd": "debug", "name": "..."} /
#                      {"cmd": "console", "show": true か false} / {"cmd": "quit"} /
#                      {"cmd": "setting", "file": "x.json", "key": "...", "value": 値, "remove": false} (0.1.55: その場で使う。保存はしない)
#   VC_GUI_ALIVE_FILE  VC コンソールが 1 秒ごとに今の時刻 (time.time() の数) を書く。本体は VC_GUI_ALIVE_SEC より古ければ「いない」とみなす。
VC_STATUS_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'media', 'vc_status.json')   # [CONFIG] (0.1.44)
VC_CMD_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'media', 'vc_cmd.txt')          # [CONFIG] (0.1.44)
VC_GUI_ALIVE_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'media', 'vc_gui_alive.txt')   # [CONFIG] (0.1.44)
VC_GUI_ALIVE_SEC = 5.0                     # [CONFIG] (0.1.44) VC コンソールの生存の印がこれより古ければ、いないとみなす [秒]
VC_STATUS_EVERY_SEC = 1.0                  # [CONFIG] (0.1.44) 状態のファイルを書き直す間隔 [秒] (変わったときはすぐ)
VC_CMD_POLL_SEC = 0.25                     # [CONFIG] (0.1.44) 命令のファイルを見る間隔 [秒]
VC_HIDE_CONSOLE = True                     # [CONFIG] (0.1.44) VC コンソールが生きている間、黒いコンソールの窓を隠す (Windows だけ)。
                                           #   False = 隠さない。VC コンソールが閉じたら、隠していた窓は出し直す


def console_window_show(show):
    """(0.1.44) このプロセスのコンソールの窓を出す / 隠す (Windows だけ)。できたら True。"""
    if os.name != 'nt':
        return False
    try:
        import ctypes
        hwnd = ctypes.windll.kernel32.GetConsoleWindow()
        if not hwnd:
            return False
        ctypes.windll.user32.ShowWindow(hwnd, 5 if show else 0)    # 5 = SW_SHOW、0 = SW_HIDE
        return True
    except Exception as e:
        print("[GUI] Warning: コンソールの窓を{}せん: {}".format('出せま' if show else '隠せま', e))
        return False


def vc_gui_alive(now=None):
    """(0.1.44) VC コンソールの生存の印が新しいか。"""
    try:
        with open(VC_GUI_ALIVE_FILE, 'r') as f:
            t = float(f.read().strip() or 0)
        return ((now or time.time()) - t) < VC_GUI_ALIVE_SEC
    except Exception:
        return False


class VcLink(object):
    """(0.1.44) 本体の側の VC コンソールとのつなぎ (上の説明)。Joystick が 1 つ持ち、毎フレーム frame() を呼ぶ。"""

    def __init__(self, owner):
        self.owner = owner
        self.console_hidden = False
        self.console_forced = None     # VC コンソールの命令で決めた出す / 隠す (None = 自動)
        self._cmd_pos = 0
        self._t_cmd = 0.0
        self._t_status = 0.0
        self._t_alive = 0.0
        self._alive = False
        self._last_status = None
        try:
            with open(VC_CMD_FILE, 'w', encoding='utf-8') as f:
                f.write('')
        except Exception as e:
            print("[GUI] Warning: {} を作れません (VC コンソールからの命令は使えません): {}".format(VC_CMD_FILE, e))

    def frame(self, now):
        if now - self._t_cmd >= VC_CMD_POLL_SEC:
            self._t_cmd = now
            self._read_commands()
        if now - self._t_alive >= 1.0:
            self._t_alive = now
            if vc_gui_alive(now):
                self._alive_miss = 0
                self._alive = True
            else:
                self._alive_miss = getattr(self, '_alive_miss', 0) + 1
                if self._alive_miss >= 3:               # 0.1.45: 書きかけを読んだだけで窓を出さない (3 回続けていなければ、いない)
                    self._alive = False
            self._console_frame()
        self._write_status(now)

    def _console_frame(self):
        if not VC_HIDE_CONSOLE and self.console_forced is None:
            return
        want_hidden = self._alive and (self.console_forced is not True) and (VC_HIDE_CONSOLE or self.console_forced is False)
        if not self._alive:
            want_hidden = False                    # VC コンソールがいないときは必ず出す (操作の手段を無くさない)
        if want_hidden != self.console_hidden:
            if console_window_show(not want_hidden):
                self.console_hidden = want_hidden
                print("[GUI] コンソールの窓を{} ({})".format('隠しました' if want_hidden else '出しました',
                      'VC コンソールが開いている' if self._alive else 'VC コンソールが閉じた'))

    def status(self):
        js = self.owner
        inp = js.inputs
        prof = os.path.basename(inp.profile_path) if (inp is not None and inp.profile_path) else None
        return {'format': 'vc-status', 'format_version': 1, 'pid': os.getpid(), 'app_version': APP_VERSION,
                'profile_file': prof, 'profile_name': inp.profile_name if inp is not None else None,
                'profiles': list_input_profiles(),
                'config_mode': bool(getattr(js, 'cfgmode', None) is not None and js.cfgmode.active),
                'console_hidden': self.console_hidden}

    def _write_status(self, now):
        try:
            st = self.status()
        except Exception as e:
            st = {'format': 'vc-status', 'error': str(e)}
        if st == self._last_status and now - self._t_status < VC_STATUS_EVERY_SEC:
            return
        self._last_status = st
        self._t_status = now
        out = dict(st)
        out['time'] = now
        try:
            tmp = VC_STATUS_FILE + '.tmp'
            with open(tmp, 'w', encoding='utf-8') as f:
                json.dump(out, f, ensure_ascii=False)
            os.replace(tmp, VC_STATUS_FILE)
        except Exception:
            pass                                   # 書けなくても操作には影響させない

    def _read_commands(self):
        try:
            if not os.path.exists(VC_CMD_FILE):
                return
            with open(VC_CMD_FILE, 'rb') as f:
                f.seek(self._cmd_pos)
                data = f.read()
        except Exception:
            return
        end = data.rfind(b'\n')
        if end < 0:
            return
        self._cmd_pos += end + 1
        for raw in data[:end].split(b'\n'):
            raw = raw.strip()
            if not raw:
                continue
            try:
                c = json.loads(raw.decode('utf-8'))
            except Exception:
                print("[GUI] Warning: 読めない命令を捨てました: {!r}".format(raw[:80]))
                continue
            try:
                self.run(c)
            except Exception as e:
                print("[GUI] Warning: 命令 {} に失敗: {}: {}".format(c.get('cmd'), type(e).__name__, e))

    def run(self, c):
        js = self.owner
        cmd = c.get('cmd')
        if cmd == 'profile_load':
            print("[GUI] VC コンソールから: プロファイル {}".format(c.get('file')))
            js.input_profile_load(os.path.basename(str(c.get('file'))))
            if js.cfgmode.active and js.inputs is not None:
                js.inputs.config_mode = True
        elif cmd == 'profile_reload':
            cur = js.inputs.profile_path if js.inputs is not None else None
            if cur:
                print("[GUI] VC コンソールから: 今のプロファイルを読み直す")
                js.input_profile_load(os.path.basename(cur), keep_prev=True)
                if js.cfgmode.active and js.inputs is not None:
                    js.inputs.config_mode = True
        elif cmd == 'debug':
            js.debug_command(str(c.get('name')))
        elif cmd == 'console':
            self.console_forced = bool(c.get('show'))   # True = 出す、False = 隠す (VC コンソールが閉じたら、どちらでも出す)
            self._console_frame()
        elif cmd == 'quit':
            js.vc_quit()
        elif cmd == 'setting':
            js.gui_setting(c)                            # 0.1.55
        else:
            print("[GUI] Warning: 知らない命令 {!r}".format(cmd))


def vc_gui_start():
    """(0.1.42) VC コンソール (vc_gui.py) を別のプロセスで開く。窓は 1 つだけ (vc_gui 側が 2 つ目を閉じる)。
    pythonw.exe があればそれで開く (黒いコンソールの窓を増やさない)。失敗したら 1 行出して続ける。"""
    import sys
    import subprocess
    pkg = os.path.dirname(os.path.abspath(__file__))
    if not os.path.exists(os.path.join(pkg, 'vc_gui.py')):
        print("[GUI] vc_gui.py が無いので VC コンソールは開きません")
        return None
    exe = sys.executable or 'python'
    w = os.path.join(os.path.dirname(exe), 'pythonw.exe')
    if os.name == 'nt' and os.path.exists(w):
        exe = w
    cmd = [exe, '-m', 'steam_vr_wheel.vc_gui']
    if VC_LOG_FILE:
        cmd += ['--log', VC_LOG_FILE]
    cmd += ['--status', VC_STATUS_FILE, '--cmd', VC_CMD_FILE, '--alive', VC_GUI_ALIVE_FILE]   # 0.1.44
    try:
        proc = subprocess.Popen(cmd, cwd=os.path.dirname(pkg))
        print("[GUI] VC コンソールを開きました (閉じたら、隠していたこの窓を出し直します)")
        return proc
    except Exception as e:
        print("[GUI] Warning: VC コンソールを開けません: {}".format(e))
        return None


# ==============================================================================
# HUD 1枚板方式 ― 構成
#   HudAssets       素材(画像・フォント)の読込
#   HudLayout       2Dレイアウト専用。部品の大きさと位置[px]だけを決める (奥行きもOpenVRも知らない)
#   HudDepth        奥行き(視差)専用。HUD全体で1つの距離と頭の位置から「オーバーレイを置く位置と幅」だけを返す (画像は触らない)
#   HudNoticeBoard  システム通知インジゲータ専用。段の構造・仮想ボタン番号のトリガー・色ルール (描画を知らない)
#   HudPlateOverlay 上の4つを使って1枚の動的テクスチャに描き、SteamVRへ送る (GL/OpenVRはここだけ)
# 設定は上の [CONFIG] ブロック。Python 3.5 で動く書き方 (f文字列などを使わない) にしてある。
# ==============================================================================
class _Bag(object):
    """属性を自由に持たせるだけの入れ物"""
    def __init__(self, **kw):
        self.__dict__.update(kw)


def _hud_media_dirs():
    this_dir = os.path.abspath(os.path.dirname(__file__))
    return [os.path.join(this_dir, 'media', 'hotas_sacc'), os.path.join(this_dir, 'media')]


def hud_load_image(filename, crop=True, quiet=False):
    """media/hotas_sacc/ → media/ の順に探して読む。crop=True は透明な余白を切り詰める。"""
    for d in _hud_media_dirs():
        path = os.path.join(d, filename)
        if os.path.exists(path):
            try:
                img = Image.open(path).convert('RGBA')
                if crop:
                    bbox = img.getchannel('A').getbbox()
                    if bbox is not None:
                        img = img.crop(bbox)
                return img
            except Exception as e:
                print("[HUD Warning] Failed to load {}: {}".format(filename, e))
                return None
    if not quiet:
        print("[HUD Warning] {} not found".format(filename))
    return None


def _hud_scaled(img, mult):
    if img is None or abs(mult - 1.0) < 1e-6:
        return img
    w = max(1, int(round(img.width * mult)))
    h = max(1, int(round(img.height * mult)))
    return img.resize((w, h), Image.LANCZOS)


def _hud_main_color(img):
    """画像の見えている部分の平均色 (にじみの色に使う)。"""
    from PIL import ImageStat
    a = img.getchannel('A')
    if a.getbbox() is None:
        return (0, 255, 42)
    st = ImageStat.Stat(img.convert('RGB'), mask=a.point(lambda v: 255 if v > 64 else 0))
    if not st.count or st.count[0] == 0:
        return (0, 255, 42)
    return tuple(int(round(v)) for v in st.mean[:3])


def hud_ss():
    """内部の絵の細かさの倍率 (HUD_RENDER_SCALE)。px で書いた設定はこれを掛けて使う。"""
    return max(0.5, min(4.0, float(HUD_RENDER_SCALE)))


def hud_glow_pad():
    """にじみで絵が広がる幅 [px]。"""
    r = max(0.0, float(HUD_GLOW_RADIUS_PX)) * hud_ss()
    s = max(0.0, float(HUD_SOFTEN_PX)) * hud_ss()
    if r <= 0.0 and s <= 0.0:
        return 0
    return int(math.ceil(2.5 * max(r, s))) + 1


def hud_glow(img, opacity=None):
    """
    にじみを付けた絵を返す (上下左右に hud_glow_pad() だけ大きくなる)。
      ・HUD_SOFTEN_PX    : 線そのものの輪郭を少しぼかす
      ・HUD_GLOW_RADIUS_PX / HUD_GLOW_STRENGTH : 同じ色の光を周りににじませる (下に敷く)
    """
    from PIL import ImageFilter
    pad = hud_glow_pad()
    if img is None:
        return img
    if pad == 0:
        return hud_fade(img, opacity)
    color = _hud_main_color(img)
    w, h = img.width + 2 * pad, img.height + 2 * pad
    a = Image.new('L', (w, h), 0)
    a.paste(img.getchannel('A'), (pad, pad))
    # 透明部分の色を主な色で埋めておく (ぼかしたときに縁が黒ずまないように)
    rgb = Image.new('RGB', (w, h), color)
    rgb.paste(img.convert('RGB'), (pad, pad), img.getchannel('A').point(lambda v: 255 if v > 0 else 0))
    soft = max(0.0, float(HUD_SOFTEN_PX)) * hud_ss()
    if soft > 0.0:
        a = a.filter(ImageFilter.GaussianBlur(soft))
    body = rgb.convert('RGBA')
    body.putalpha(a)
    radius = max(0.0, float(HUD_GLOW_RADIUS_PX)) * hud_ss()
    strength = _hud_clamp(HUD_GLOW_STRENGTH, 0.0, 1.0)
    if radius <= 0.0 or strength <= 0.0:
        return hud_fade(body, opacity)
    ga = a.filter(ImageFilter.GaussianBlur(radius)).point(lambda v: int(min(255, v * strength * 1.6)))
    out = Image.new('RGBA', (w, h), tuple(color) + (0,))
    out.putalpha(ga)
    out.alpha_composite(body)
    return hud_fade(out, opacity)


def hud_fade(img, opacity=None):
    """HUD_OPACITY (opacity を渡せばその値) だけ透かす (線・文字・記号用。薄板や縦線には使わない)。"""
    op = _hud_clamp(HUD_OPACITY if opacity is None else opacity, 0.0, 1.0)
    if img is None or op >= 0.999:
        return img
    if img.mode != 'RGBA':
        img = img.convert('RGBA')
    out = img.copy()
    out.putalpha(img.getchannel('A').point(lambda v: int(v * op + 0.5)))
    return out


def hud_fade_by(img, a):
    """絵全体を a (0～1) 倍の濃さにする (起動時の表示を消すとき)。"""
    out = img.copy()
    out.putalpha(img.getchannel('A').point(lambda v: int(v * a + 0.5)))
    return out


def _hud_recolor(img, rgb):
    """画像の形(アルファ)はそのままで、色だけ rgb に塗り替える。"""
    solid = Image.new('RGBA', img.size, tuple(rgb[:3]) + (255,))
    solid.putalpha(img.getchannel('A'))
    return solid


def _hud_blit(canvas, img, pos):
    """アルファ合成。キャンバスの外へはみ出してもクリップする。"""
    x, y = int(pos[0]), int(pos[1])
    cw, ch = canvas.size
    sx0 = max(0, -x)
    sy0 = max(0, -y)
    sx1 = min(img.width, cw - x)
    sy1 = min(img.height, ch - y)
    if sx1 <= sx0 or sy1 <= sy0:
        return
    canvas.alpha_composite(img.crop((sx0, sy0, sx1, sy1)), dest=(x + sx0, y + sy0))


def _hud_knockout_lut(top):
    """
    絵の不透明度 a → 下の薄板を抜く割合 (0～255)。top = その絵の線の本体の不透明度 (いちばん濃いところ)。
    本体 (a が top の 9 割以上) は全部抜き、薄いにじみ (top の 45% 以下) は抜かない。間はなめらかに。
    """
    top = max(1, int(top))
    lo, hi = 0.45 * top, 0.9 * top
    return [0 if v <= lo else (255 if v >= hi else int(255 * (v - lo) / (hi - lo))) for v in range(256)]


def _hud_blit_ko(canvas, img, pos):
    """
    _hud_blit と同じだが、先に canvas (下の薄板) の、img の線・文字の形の所だけ透明にする (HUD_PANEL_KNOCKOUT)。
    薄板の灰色と線の色が混ざらず、線は景色の上に直接重なる。薄板が無い所には何も起きない。
    """
    if HUD_PANEL_KNOCKOUT and img is not None:
        from PIL import ImageChops
        x, y = int(pos[0]), int(pos[1])
        cw, ch = canvas.size
        sx0, sy0 = max(0, -x), max(0, -y)
        sx1, sy1 = min(img.width, cw - x), min(img.height, ch - y)
        if sx1 > sx0 and sy1 > sy0:
            a = img.getchannel('A').crop((sx0, sy0, sx1, sy1))
            top = a.getextrema()[1]
            if top > 0:
                k = a.point(_hud_knockout_lut(top))
                box = (x + sx0, y + sy0, x + sx1, y + sy1)
                region = canvas.crop(box)
                region.putalpha(ImageChops.multiply(region.getchannel('A'), ImageChops.invert(k)))
                canvas.paste(region, box)
    _hud_blit(canvas, img, pos)


def _hud_clamp(v, lo, hi):
    try:
        v = float(v)
    except (TypeError, ValueError):
        return 0.0
    if v != v or v in (float('inf'), float('-inf')):
        return 0.0
    return max(lo, min(hi, v))


def _hud_split_frame(frame):
    """ゲージ+ボックス一体画像から、ゲージ(左)とボックス(右)の矩形 (l,t,r,b) と枠線の太さを求める。"""
    a = frame.getchannel('A')
    filled = [a.crop((x, 0, x + 1, frame.height)).getbbox() is not None for x in range(frame.width)]
    runs = []
    start = None
    for x, on in enumerate(filled + [False]):
        if on and start is None:
            start = x
        elif not on and start is not None:
            runs.append((start, x))
            start = None
    if len(runs) < 2:
        cut = max(1, int(frame.width * 0.17))
        runs = [(0, cut), (cut, frame.width)]
    rects = []
    for x0, x1 in (runs[0], runs[-1]):
        l, t, r, b = a.crop((x0, 0, x1, frame.height)).getbbox() or (0, 0, x1 - x0, frame.height)
        rects.append((x0 + l, t, x0 + r, b))

    def border(rect):
        l, t, r, b = rect
        y = t + (b - t) // 4      # 中央の十字仕切りを避ける
        n = 0
        for x in range(l, r):
            if a.getpixel((x, y)) > 0:
                n += 1
            else:
                break
        return max(1, n)

    return rects[0], rects[1], border(rects[0]), border(rects[1])


_HUD_PART_KEYS = ('image', 'text', 'text_fn', 'reserve', 'align', 'box', 'font', 'size', 'btn_scale', 'recolor')
HUD_PART_HIDDEN = '\x00hidden'             # (0.1.42) hud_row_texts の印: この部品は今は見せない (場所だけ空ける)


def hud_normalize_notice_rows(rows):
    """HUD_NOTICE_ROWS の各段に既定値を補い、中身を 'parts' (部品のリスト) の形にそろえる。"""
    out = []
    for i, r in enumerate(rows):
        row = dict(r)
        row.setdefault('id', 'row{}'.format(i))
        row['on'] = list(row.get('on', []))
        row['hold_sec'] = max(0.0, float(row.get('hold_sec', 0.0)))
        row['color'] = tuple(row.get('color', HUD_COLOR_GREEN))
        rules = []
        for rule in row.get('color_rules', []):
            rules.append({'when': list(rule.get('when', [])), 'color': tuple(rule['color'])})
        row['color_rules'] = rules
        row['panel'] = bool(row.get('panel', True))
        if 'parts' in row:
            parts = [dict(pt) for pt in row['parts']]
        else:
            parts = [dict((k, row[k]) for k in _HUD_PART_KEYS if k in row)]
        for pt in parts:
            pt['box'] = bool(pt.get('box', False))
            pt['recolor'] = bool(pt.get('recolor', False))
            pt.setdefault('font', HUD_TEXT_FONT)
            pt.setdefault('align', 'right')
            if not pt.get('image') and not pt.get('text_fn') and not pt.get('text'):
                pt['text'] = '[{}]'.format(row['id'])
            pt['on'] = list(pt['on'] or []) if pt.get('on') is not None else None     # 0.1.42: 部品ごとの 'on'
        row['parts'] = parts
        # 色が見た目に効くのは「文字」か「recolor する画像」だけ
        row['uses_color'] = any((not pt.get('image')) or pt['recolor'] for pt in parts)
        # (0.1.42) 部品ごとの 'on' があるか (あれば、信号で部品の見せ方が変わる)
        row['part_on'] = any(pt['on'] is not None for pt in parts)
        # 毎回文字を作る部品があるか (あれば、その文字が変わったときだけ描き直す)
        row['dynamic'] = any(callable(pt.get('text_fn')) for pt in parts) or row['part_on']
        out.append(row)
    return out


def hud_row_texts(row, values, sig=None):
    """'text_fn' を持つ部品の文字を作る (その他の部品は None)。関数が失敗したら '?'。
    (0.1.42) 部品の 'on' の信号がどれも OFF なら HUD_PART_HIDDEN (sig = {信号: bool}。None なら全部 OFF)。"""
    texts = []
    for pt in row['parts']:
        if pt.get('on') is not None and not any((sig or {}).get(n) for n in pt['on']):
            texts.append(HUD_PART_HIDDEN)
            continue
        fn = pt.get('text_fn')
        if callable(fn):
            try:
                texts.append(str(fn(values)))
            except Exception:
                texts.append('?')
        else:
            texts.append(None)
    return tuple(texts)


class HudAssets(object):
    """素材の読込。画像は起動時に1回だけ読む。"""

    def __init__(self):
        green = HUD_COLOR_GREEN
        self.fonts = HudFonts()
        self._raw = {}
        self._row_cache = {}
        self._part_cache = {}     # 部品ごとの文字の大きさ・確保する幅

        self.frame = None
        for fname in HUD_FRAME_FILES:
            self.frame = hud_load_image(fname, quiet=True)
            if self.frame is not None:
                break
        if self.frame is None:
            self.frame = self._fallback_frame()
        self.yawline = hud_load_image(HUD_YAWLINE_FILE)
        if self.yawline is None:
            self.yawline = Image.new('RGBA', (5, 152), green)
        self.cross = hud_load_image(HUD_CROSS_FILE)
        if self.cross is None:
            self.cross = Image.new('RGBA', (20, 20), (0, 0, 0, 0))
            d = ImageDraw.Draw(self.cross)
            d.line([(0, 0), (19, 19)], fill=green, width=2)
            d.line([(0, 19), (19, 0)], fill=green, width=2)
        self.pov = hud_load_image(HUD_POV_FILE)

        self.bar_color = HUD_BAR_COLOR_NORMAL
        if self.bar_color is None:
            px = None
            pixel = hud_load_image('throttlebar_pixel.png', quiet=True)
            if pixel is not None:
                px = pixel.getpixel((pixel.width // 2, pixel.height // 2))
            if px is None or px[3] == 0:
                px = self.frame.getpixel((0, self.frame.height // 2))
            self.bar_color = (px[0], px[1], px[2]) if px[3] > 0 else (0, 255, 42)

    def _fallback_frame(self):
        green = (0, 255, 0, 255)
        g = Image.new('RGBA', (30, 221), (0, 0, 0, 0))
        ImageDraw.Draw(g).rectangle([0, 0, 29, 220], outline=green, width=4)
        b = Image.new('RGBA', (152, 152), (0, 0, 0, 0))
        d = ImageDraw.Draw(b)
        d.rectangle([0, 0, 151, 151], outline=green, width=4)
        d.line([(75, 0), (75, 151)], fill=green, width=4)
        d.line([(0, 75), (151, 75)], fill=green, width=4)
        f = Image.new('RGBA', (30 + 24 + 152, 221), (0, 0, 0, 0))
        f.alpha_composite(g, dest=(0, 0))
        f.alpha_composite(b, dest=(54, 221 - 152))
        return f

    def raw_image(self, name):
        if name not in self._raw:
            self._raw[name] = hud_load_image(name)
        return self._raw[name]

    def row_art(self, row, color, mult, texts=None):
        """
        通知の段1つ分の絵を color で作る。部品 ('parts') を左から並べ、高さの真ん中をそろえる。
        texts = 'text_fn' の部品に入れる文字 (hud_row_texts の結果)。None なら 'reserve' の文字で作る (レイアウト用)。
        同じ組み合わせは使い回す。
        """
        key = (row['id'], tuple(color) if color else None, mult, texts)
        img = self._row_cache.get(key)
        if img is not None:
            return img
        c = tuple(color) if color else tuple(row['color'])
        height = max(4, int(round(row.get('height', HUD_NOTICE_ROW_HEIGHT_PX) * mult)))   # 段の高さ [px]
        arts = []
        for i, pt in enumerate(row['parts']):
            text = texts[i] if (texts is not None and texts[i] is not None) else None
            arts.append(self._part_art(row, i, pt, c, height, mult, text))
        gap = int(round(HUD_NOTICE_PART_GAP_PX * mult)) if len(arts) > 1 else 0
        w = sum(a.width for a in arts) + gap * (len(arts) - 1)
        h = max(a.height for a in arts)
        img = Image.new('RGBA', (max(1, w), max(1, h)), (0, 0, 0, 0))
        x = 0
        for a in arts:
            img.alpha_composite(a, dest=(x, (h - a.height) // 2))
            x += a.width + gap
        img = hud_glow(img)
        if len(self._row_cache) > 512:
            self._row_cache.clear()
        self._row_cache[key] = img
        return img

    def _part_art(self, row, i, pt, c, height, mult, text):
        """段の中の部品1つ (にじみ前)。(0.1.42) text が HUD_PART_HIDDEN なら、見せるときと同じ大きさの透明な絵 (場所だけ空ける)。"""
        if text == HUD_PART_HIDDEN:
            shown = self._part_art_shown(row, i, pt, c, height, mult, None)
            return Image.new('RGBA', shown.size, (0, 0, 0, 0))
        return self._part_art_shown(row, i, pt, c, height, mult, text)

    def _part_art_shown(self, row, i, pt, c, height, mult, text):
        """段の中の部品1つを見せるときの絵 (にじみ前)。"""
        if pt.get('image'):
            raw = self.raw_image(pt['image'])
            if raw is not None:
                img = raw.resize((max(1, int(round(raw.width * height / float(raw.height)))), height), Image.LANCZOS)
                return _hud_recolor(img, c) if pt['recolor'] else img
            text = '[{}]'.format(pt['image'])
        if text is None:
            text = pt.get('text') or pt.get('reserve') or ''
        item = {'text': text, 'font': pt['font'], 'color': c,
                'btn_scale': pt.get('btn_scale', 1.0), 'box': pt['box'],
                'size': self._part_size(row, i, pt, height, mult)}
        img = self.fonts.render(item)
        reserve = pt.get('reserve')
        if reserve:
            # 'reserve' の文字が入る幅を確保し、その中で寄せる (数字が変わっても段の幅が変わらない)
            rkey = (row['id'], i, mult, 'w')
            rw = self._part_cache.get(rkey)
            if rw is None:
                rw = self.fonts.render(dict(item, text=reserve)).width
                self._part_cache[rkey] = rw
            if img.width < rw:
                canvas = Image.new('RGBA', (rw, img.height), (0, 0, 0, 0))
                al = pt.get('align', 'right')
                x = rw - img.width if al == 'right' else ((rw - img.width) // 2 if al == 'center' else 0)
                canvas.alpha_composite(img, dest=(x, 0))
                img = canvas
        return img

    def _part_size(self, row, i, pt, height, mult):
        """
        文字の大きさ (フォントの size)。部品ごとに1回だけ決めて覚える (値が変わっても大きさは変わらない)。
        枠付きは「枠の外側」、枠なしは「文字」を目標の高さにする (枠なしの文字は、枠付きの中の文字と同じ大きさ)。
        """
        if 'size' in pt:
            return pt['size'] * mult
        skey = (row['id'], i, mult, 's')
        size = self._part_cache.get(skey)
        if size is not None:
            return size
        target = height if pt['box'] else max(4, int(round(height / HudFonts.BOX_HEIGHT_RATIO)))
        probe = {'text': pt.get('reserve') or pt.get('text') or 'H0', 'font': pt['font'], 'color': (255, 255, 255, 255),
                 'btn_scale': pt.get('btn_scale', 1.0), 'box': pt['box'], 'size': float(height)}
        for _ in range(2):          # 2回補正すればほぼぴったり
            h = self.fonts.render(probe).height
            if h <= 0 or abs(h - target) <= 1:
                break
            probe['size'] = max(4.0, probe['size'] * target / float(h))
        self._part_cache[skey] = probe['size']
        return probe['size']


class HudLayout(object):
    """
    2Dレイアウト専用。部品の「大きさ」と「位置」をピクセルで決めるだけで、奥行き(視差)も OpenVR も知らない。
    座標はすべて 基準点(HUD_PLATE_POS) を原点とした px (右+, 下+)。板(窓)の左上を原点にした位置が base。
    """

    def __init__(self, assets, rows, mpp, size_mult=None, extra_margin_x=0):
        self.assets = assets
        self.rows = rows
        self.extra_margin_x = max(0, int(extra_margin_x))   # 立体視で左右の目の絵がずれる分 (窓を横に広げる)
        self.mult = size_mult or {}        # 部品ごとの大きさの倍率 (内部用。既定はすべて 1.0)
        self.mpp = float(mpp)
        # 0.1.60: 'table' の置き方。HUD_LOG_SIZE_M などの実寸 [m] は、HUD_SCALE を掛けた 1px の実寸で px にする (部品の位置は度)
        self.table = str(HUD_LAYOUT) == 'table'
        self.mpp_real = self.mpp * float(HUD_SCALE)
        eo = HUD_DEPTH_EYE_OFFSET
        self.view_d = max(0.05, float(eo[2]) if eo is not None else abs(float(HUD_PLATE_POS[2])))   # 基準の目 → 板 [m] (度を板の位置にする)
        self.b_geo = None                  # 'table': B の段の (中心 x, 上端 y) [px]。コンフィグの段と版の表記の基準
        self.panel_on = bool(HUD_PANEL_ENABLED)
        self.ss = hud_ss()
        self.panel_m = max(0, int(round(HUD_PANEL_MARGIN_PX * self.ss))) if self.panel_on else 0
        a = int(round(255 * _hud_clamp(HUD_PANEL_ALPHA, 0.0, 1.0)))
        self.panel_rgba = tuple(HUD_PANEL_COLOR[:3]) + (a,)
        self._build_indicator()
        self._build_texts()
        self._build_rows()
        self._build_version()
        self._build_log()
        self.splash = None
        self._build_window()          # 起動時の表示の位置 (自動) は、ほかの部品で決まる窓から決める
        self._build_splash()
        self._build_window()
        if self.table and HUD_LAYOUT_LOG:
            self._print_table()

    # ---- 0.1.60: 'table' の置き方の道具 ----
    def _m2px(self, xy):
        """実寸 (右, 上) [m] → 基準点からの px (右+, 下+)。"""
        return (float(xy[0]) / self.mpp_real, -float(xy[1]) / self.mpp_real)

    def _deg2px(self, hv):
        """0.1.60: 向き (水平角 右+, 垂直角 上+) [度] → 基準点からの px。板の上の実寸 = 距離 * tan(角度)。"""
        d = self.view_d
        k = float(HUD_PART_ANGLE_SCALE)                    # 部品の密度 (角度に一律の倍率)
        return self._m2px((d * math.tan(math.radians(float(hv[0]) * k)), d * math.tan(math.radians(float(hv[1]) * k))))

    def set_clip(self, ws, wws):
        """0.1.60: 覗く窓の大きさを 全体の倍率 ws と横の倍率 wws から決める ('table' のみ。板・部品は変えない)。"""
        ws = _hud_clamp(float(ws), 0.1, 3.0)
        wws = _hud_clamp(float(wws), 0.1, 3.0)
        cw = float(HUD_WINDOW_BASE_M[0]) * ws * wws / self.mpp_real
        ch = float(HUD_WINDOW_BASE_M[1]) * ws / self.mpp_real
        self.clip_w, self.clip_h = max(8, int(round(cw))), max(8, int(round(ch)))

    def _px2m(self, cx, cy):
        return (cx * self.mpp_real, -cy * self.mpp_real)

    def _above_b(self, name, w, h):
        """'table' で、B の段を基準にした部品 (name = 'cfg' / 'version') の中心 [px]。B が無い・'abs' のときは HUD_PART_POS_DEG。"""
        ab = HUD_ABOVE_B_M.get(name) if isinstance(HUD_ABOVE_B_M, dict) else None
        if str(HUD_CFG_VERSION_REF) == 'b_top' and ab is not None and self.b_geo is not None:
            bcx, btop = self.b_geo
            bottom = btop - float(ab[1]) / self.mpp_real
            return (bcx + float(ab[0]) / self.mpp_real, bottom - h / 2.0)
        if name in HUD_PART_POS_DEG:
            return self._deg2px(HUD_PART_POS_DEG[name])
        return None

    def _print_table(self):
        """起動時に 1 行: 板と覗く窓の大きさ [m] と、部品の中心の向き [度] (HUD_PART_POS_DEG と同じ書き方)。ずれを確かめる手がかり。"""
        try:
            items = []

            def add(name, g):
                if g is None:
                    return
                x, y = self._px2m(g.topleft[0] + g.size[0] / 2.0, g.topleft[1] + g.size[1] / 2.0)
                d = self.view_d
                items.append('{} ({:+.2f}, {:+.2f})'.format(name, math.degrees(math.atan(x / d)), math.degrees(math.atan(y / d))))
            add('IND', self.ind)
            add('LOG', self.log)
            for i, g in enumerate(self.row_geo):
                rid = str(self.rows[i].get('id', '')) if i < len(self.rows) else ''
                if rid.startswith(tuple(str(v) for v in (HUD_CENTER_CORE_SKIP or ()))):
                    continue
                add(rid, g)
            add('VER', self.version)
            wl, wt, wr, wb = self.window
            print("[HUD] 配置 (table): 板 {:.3f} x {:.3f} m、覗く窓 {:.3f} x {:.3f} m (どちらも中心 = 基準点 = 十字線)、"
                  "部品の中心 (水平角 右+, 垂直角 上+) [度]: {}".format(
                      (wr - wl) * self.mpp_real, (wb - wt) * self.mpp_real,
                      self.clip_w * self.mpp_real, self.clip_h * self.mpp_real, ', '.join(items)))
        except Exception as e:
            print("[HUD Warning] 配置のログを出せません: {}".format(e))

    # ---- 操作インジゲータ ----
    def _build_indicator(self):
        mult = self.mult.get('indicator', 1.0)
        a = self.assets
        frame = _hud_scaled(a.frame, mult)
        gauge, box, g_bd, b_bd = _hud_split_frame(frame)
        fw, fh = frame.size
        rects = [(0, 0, fw, fh)]
        gap = max(1, int(round(HUD_POV_GAP * mult)))
        pov = None
        pov_xy = None
        if a.pov is not None:
            if HUD_POV_ICON_SIZE is not None:
                size = int(round(HUD_POV_ICON_SIZE * mult))
            else:
                avail = box[1] - gauge[1] - gap          # ゲージ上端～ボックス上端の空き
                size = min(avail, box[2] - box[0]) if avail >= 8 else int(round(HUD_POV_ICON_FALLBACK * mult))
            size = max(1, size)
            pov = a.pov.resize((size, max(1, int(round(a.pov.height * size / float(a.pov.width))))),
                               Image.LANCZOS)
            pov_xy = (box[0], box[1] - gap - pov.height)
            rects.append((pov_xy[0], pov_xy[1], pov_xy[0] + pov.width, pov_xy[1] + pov.height))
        minx = min(r[0] for r in rects)
        miny = min(r[1] for r in rects)
        maxx = max(r[2] for r in rects)
        maxy = max(r[3] for r in rects)
        bw, bh = maxx - minx, maxy - miny

        yaw = _hud_scaled(a.yawline, mult)
        cross = _hud_scaled(a.cross, mult)
        m = max(self.panel_m, int(round(HUD_INDICATOR_PANEL_PAD_PX * mult))) if self.panel_on else 0
        gp = hud_glow_pad()
        pad = max(m, (cross.width + 1) // 2, (cross.height + 1) // 2, (yaw.width + 1) // 2) + 1 + gp
        ox, oy = pad - minx, pad - miny              # 一体画像の座標 → 層の内側の座標

        def sc(v):
            return max(0, int(round(v * mult)))

        gl, gt, gr, gb = gauge[0] + ox, gauge[1] + oy, gauge[2] + ox, gauge[3] + oy
        bar_x0 = gl + g_bd + sc(HUD_BAR_MARGIN_X)
        bar_x1 = gr - g_bd - sc(HUD_BAR_MARGIN_X)
        bar_y0 = gt + g_bd + sc(HUD_BAR_MARGIN_TOP)
        bar_y1 = gb - g_bd - sc(HUD_BAR_MARGIN_BOTTOM)
        if bar_x1 <= bar_x0:
            bar_x1 = bar_x0 + 1
        if bar_y1 <= bar_y0:
            bar_y1 = bar_y0 + 1

        inset = (b_bd / 2.0) if HUD_EDGE_INSET_PX is None else float(HUD_EDGE_INSET_PX) * mult
        bl, bt, br, bb = box[0] + ox, box[1] + oy, box[2] + ox, box[3] + oy

        g = _Bag()
        g.frame, g.pov, g.yaw, g.cross = frame, pov, yaw, cross
        # にじみ付きの絵 (位置は元の絵の左上から glow_pad だけ左上へずらして描く)
        g.glow_pad = gp
        g.frame_g = hud_glow(frame)
        g.pov_g = hud_glow(pov) if pov is not None else None
        g.yaw_g = hud_glow(yaw)
        g.cross_g = hud_glow(cross)
        g.frame_xy = (ox, oy)
        g.pov_xy = (pov_xy[0] + ox, pov_xy[1] + oy) if pov is not None else None
        g.size = (bw + 2 * pad, bh + 2 * pad)
        g.content_pad = pad          # 層の左上から、部品 (一体画像とアイコン) の左上まで [px]
        g.panel_m = m                # 薄板が部品からはみ出す幅 [px]
        if self.panel_on:
            g.panel_img = Image.new('RGBA', (bw + 2 * m, bh + 2 * m), self.panel_rgba)
            g.panel_xy = (pad - m, pad - m)
        else:
            g.panel_img = None
            g.panel_xy = (0, 0)
        g.bar_x0, g.bar_x1, g.bar_y0, g.bar_y1 = bar_x0, bar_x1, bar_y0, bar_y1
        g.bar_w = bar_x1 - bar_x0
        g.bar_inner_h = bar_y1 - bar_y0
        g.box_cx, g.box_cy = (bl + br) / 2.0, (bt + bb) / 2.0
        g.travel_x = max(0.0, (br - bl) / 2.0 - inset)
        g.travel_y = max(0.0, (bb - bt) / 2.0 - inset)
        g.center = (HUD_INDICATOR_OFFSET[0] / self.mpp, -HUD_INDICATOR_OFFSET[1] / self.mpp)
        if self.table and 'indicator' in HUD_PART_POS_DEG:
            g.center = self._deg2px(HUD_PART_POS_DEG['indicator'])       # 0.1.60
        g.topleft = (int(round(g.center[0] - g.size[0] / 2.0)), int(round(g.center[1] - g.size[1] / 2.0)))
        self.ind = g

    # ---- 文字 (HUD_TEXT_ITEMS) ----
    def _build_texts(self):
        self.texts = []
        mult = self.mult.get('text', 1.0)
        for item in HUD_TEXT_ITEMS:
            try:
                it = dict(item)
                it['size'] = it.get('size', 16) * mult
                art = hud_glow(self.assets.fonts.render(it))
            except Exception as e:
                print("[HUD Warning] text item skipped ({}): {}".format(item, e))
                continue
            panel = self.panel_on and bool(item.get('panel', False))
            m = self.panel_m if panel else 0
            img = Image.new('RGBA', (art.width + 2 * m, art.height + 2 * m), (0, 0, 0, 0))
            if panel:
                img.alpha_composite(Image.new('RGBA', img.size, self.panel_rgba))
            _hud_blit_ko(img, art, (m, m))
            dx, dy = item.get('pos', (0.0, 0.0))
            cx = self.ind.center[0] + dx / self.mpp
            cy = self.ind.center[1] - dy / self.mpp
            self.texts.append(_Bag(img=img, size=img.size,
                                   topleft=(int(round(cx - img.width / 2.0)), int(round(cy - img.height / 2.0)))))
        if self.table and HUD_BANK_SCALE and 'bank' in HUD_PART_POS_DEG:
            try:
                self.texts.append(self._build_bank())       # 0.1.61: バンク角の目盛り (動かない絵)
            except Exception as e:
                print("[HUD Warning] バンク角の目盛りを作れません: {}".format(e))

    def _build_bank(self):
        """(0.1.61) バンク角の目盛り。十字線 (基準点 = px の原点) を中心に、半径 = HUD_PART_POS_DEG['bank'] の下向きの距離の弧に、
        HUD_BANK_TICKS_DEG の角度で外向きの短い線を引く (左右対称)。真下 (0°) と指す印は出さない。"""
        R = abs(self._deg2px(HUD_PART_POS_DEG['bank'])[1])
        short_l = float(HUD_BANK_TICK_M[0]) / self.mpp_real
        long_l = float(HUD_BANK_TICK_M[1]) / self.mpp_real
        lw = max(1, int(round(float(HUD_BANK_LINE_PX) * self.ss)))
        pad = int(long_l + lw * 2 + 4)
        segs = []
        for a in HUD_BANK_TICKS_DEG:
            L = long_l if a in HUD_BANK_LONG_DEG else short_l
            for sgn in (-1, 1):
                t = math.radians(float(a) * sgn)
                ux, uy = math.sin(t), math.cos(t)              # 中心から真下を 0° として外向き (y は下 +)
                segs.append(((R * ux, R * uy), ((R + L) * ux, (R + L) * uy)))
        xs = [p[0] for sg in segs for p in sg]
        ys = [p[1] for sg in segs for p in sg]
        x0, y0 = min(xs) - pad, min(ys) - pad
        w, h = int(max(xs) - x0 + pad) + 1, int(max(ys) - y0 + pad) + 1
        img = Image.new('RGBA', (w, h), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        col = tuple(HUD_COLOR_GREEN)
        for (ax, ay), (bx, by) in segs:
            d.line([ax - x0, ay - y0, bx - x0, by - y0], fill=col, width=lw)
        img = hud_glow(img)
        gp = hud_glow_pad()
        return _Bag(img=img, size=img.size, topleft=(int(round(x0 - gp)), int(round(y0 - gp))))

    # ---- 通知の段 ----
    def _build_rows(self):
        self.row_geo = []
        mult = self.mult.get('notice', 1.0)
        sizes = []
        for row in self.rows:
            art = self.assets.row_art(row, row['color'], mult)
            m = self.panel_m if (self.panel_on and row['panel']) else 0
            sizes.append((art.width + 2 * m, art.height + 2 * m, m))
        colw = max([s[0] for s in sizes] or [0])
        ax = HUD_NOTICE_OFFSET[0] / self.mpp
        ay = -HUD_NOTICE_OFFSET[1] / self.mpp
        self.notice_col = (ax, colw)        # 通知の列の中心 x と幅 (バージョン表記の位置合わせに使う)
        if self.table:
            self._build_rows_table(sizes, colw)
            return
        prev_cy = None
        prev_h = 0
        prev_space = 0.0
        for i, (w, h, m) in enumerate(sizes):
            cy = ay if i == 0 else prev_cy + prev_h / 2.0 + HUD_NOTICE_ROW_GAP_PX * self.ss + prev_space + h / 2.0
            if HUD_NOTICE_ALIGN == 'left':
                cx = ax - colw / 2.0 + w / 2.0
            elif HUD_NOTICE_ALIGN == 'right':
                cx = ax + colw / 2.0 - w / 2.0
            else:
                cx = ax
            self.row_geo.append(_Bag(size=(w, h), margin=m,
                                     topleft=(int(round(cx - w / 2.0)), int(round(cy - h / 2.0)))))
            prev_cy, prev_h = cy, h
            prev_space = float(self.rows[i].get('space_after_px', 0)) * mult

    def _build_rows_table(self, sizes, colw):
        """
        0.1.60 'table': 段を HUD_PART_POS_DEG の位置 (中心) に置く。コンフィグの段は B の段の上端が基準 (HUD_CFG_VERSION_REF)。
        位置の無い段は、通知の列 (HUD_ROW_OWN_PLACE_IDS に無い段) のいちばん下の段の下に、左端をそろえて積む。
        段の順番 (HUD_NOTICE_ROWS) は B が先なので、B を置いてからコンフィグの段を置ける。
        """
        own = tuple(str(v) for v in (HUD_ROW_OWN_PLACE_IDS or ()))
        gap = HUD_NOTICE_ROW_GAP_PX * self.ss
        cur = None                            # 通知の列のいちばん下の段: (左端, 中心 y, 高さ, 後ろの空き)
        dbg_bottom = {}                       # 0.1.61: デバッグ用の段の積み場所ごとの、いちばん下の段の下端 y
        for i, (w, h, m) in enumerate(sizes):
            row = self.rows[i]
            rid = str(row.get('id', ''))
            c = None
            anchor = None
            for head, key in (HUD_DEBUG_ROW_PLACE or []):
                if rid.startswith(head) and key in HUD_PART_POS_DEG:
                    anchor = key
                    break
            if anchor is not None:                       # 0.1.61: デバッグ用の段は決まった場所から下へ積む (通知の列に数えない)
                ax0, ay0 = self._deg2px(HUD_PART_POS_DEG[anchor])
                top = dbg_bottom[anchor] + gap if anchor in dbg_bottom else ay0
                dbg_bottom[anchor] = top + h
                geo = _Bag(size=(w, h), margin=m, topleft=(int(round(ax0 - w / 2.0)), int(round(top))))
                self.row_geo.append(geo)
                continue
            if rid == 'cfg':
                c = self._above_b('cfg', w, h)
            elif rid in HUD_PART_POS_DEG:
                c = self._deg2px(HUD_PART_POS_DEG[rid])
            if c is None:
                if cur is None:
                    left = HUD_NOTICE_OFFSET[0] / self.mpp - colw / 2.0
                    cy = -HUD_NOTICE_OFFSET[1] / self.mpp
                else:
                    left = cur[0]
                    cy = cur[1] + cur[2] / 2.0 + gap + cur[3] + h / 2.0
                cx = left + w / 2.0
            else:
                cx, cy = c
            geo = _Bag(size=(w, h), margin=m, topleft=(int(round(cx - w / 2.0)), int(round(cy - h / 2.0))))
            self.row_geo.append(geo)
            if rid == 'B':
                self.b_geo = (cx, geo.topleft[1])
                self.notice_col = (cx, colw)
            if rid not in own:
                cur = (geo.topleft[0], cy, h, float(row.get('space_after_px', 0)) * self.mult.get('notice', 1.0))

    def _static_text(self, text, size, color, panel, opacity=None):
        """にじみ + (必要なら) 薄板付きの文字の絵。"""
        art = hud_glow(self.assets.fonts.render({'text': text, 'font': HUD_TEXT_FONT, 'size': size, 'color': color}),
                       opacity)
        m = self.panel_m if (self.panel_on and panel) else 0
        img = Image.new('RGBA', (art.width + 2 * m, art.height + 2 * m), (0, 0, 0, 0))
        if m:
            img.alpha_composite(Image.new('RGBA', img.size, self.panel_rgba))
        _hud_blit_ko(img, art, (m, m))
        return img, m

    # ---- バージョン表記 (通知の段の数段上 = 右上の端) ----
    def _build_version(self):
        self.version = None
        if not HUD_VERSION_SHOW:
            return
        mult = self.mult.get('notice', 1.0)
        img, m = self._static_text(app_version_short(), float(HUD_VERSION_FONT_PX) * mult,
                                   tuple(HUD_VERSION_COLOR), HUD_VERSION_PANEL)
        if self.table:
            c = self._above_b('version', img.width, img.height)      # 0.1.60
            if c is not None:
                self.version = _Bag(img=img, size=img.size,
                                    topleft=(int(round(c[0] - img.width / 2.0)), int(round(c[1] - img.height / 2.0))))
                return
        ax, colw = self.notice_col
        top0 = self.row_geo[0].topleft[1] if self.row_geo else int(round(-HUD_NOTICE_OFFSET[1] / self.mpp))
        step = (HUD_NOTICE_ROW_HEIGHT_PX + HUD_NOTICE_ROW_GAP_PX) * mult
        bottom = top0 - float(HUD_VERSION_ROWS_ABOVE) * step
        w = img.width
        gp = hud_glow_pad()
        if HUD_VERSION_ALIGN == 'right':
            # HUD の右端 (いちばん右まで出ている部品の右端。窓の余白 HUD_PLATE_MARGIN_PX の内側) に右揃え
            rights = [g.topleft[0] + g.size[0] for g in [self.ind] + self.texts + self.row_geo]
            x = max(rights) - w
        elif HUD_NOTICE_ALIGN == 'left':
            x = ax - colw / 2.0 - gp          # 文字の左端を通知の列の左端 (段の薄板の左端) にそろえる
        elif HUD_NOTICE_ALIGN == 'right':
            x = ax + colw / 2.0 - w + gp
        else:
            x = ax - w / 2.0
        self.version = _Bag(img=img, size=img.size, topleft=(int(round(x)), int(round(bottom - img.height))))

    # ---- 起動時の表示 (中央に大きくシステム名とバージョン) ----
    def _build_splash(self):
        self.splash = None
        if not HUD_SPLASH_SEC or float(HUD_SPLASH_SEC) <= 0:
            return
        mult = self.mult.get('notice', 1.0)
        c = tuple(HUD_SPLASH_COLOR)
        op = HUD_SPLASH_OPACITY
        title, _ = self._static_text(APP_NAME, float(HUD_SPLASH_TITLE_PX) * mult, c, False, op)
        sub, _ = self._static_text('VERSION {}   (BASE: STEAM-VR-WHEEL {})'.format(APP_VERSION, APP_BASE_VERSION),
                                   float(HUD_SPLASH_SUB_PX) * mult, c, False, op)
        gap = int(round(HUD_SPLASH_SUB_PX * 0.6 * mult))
        pa = _hud_clamp(HUD_SPLASH_PANEL_ALPHA, 0.0, 1.0)
        m = int(round(HUD_SPLASH_SUB_PX * 0.8 * mult)) if pa > 0 else 0       # 文字の周りの板の余白
        w = max(title.width, sub.width) + 2 * m
        h = title.height + gap + sub.height + 2 * m
        img = Image.new('RGBA', (w, h), (0, 0, 0, 0))
        if pa > 0:
            # 後ろの HUD の部品 (この層の下に描かれる) や明るい景色を隠す濃い板
            img.alpha_composite(Image.new('RGBA', img.size, tuple(HUD_PANEL_COLOR[:3]) + (int(round(255 * pa)),)))
        _hud_blit_ko(img, title, ((w - title.width) // 2, m))
        _hud_blit_ko(img, sub, ((w - sub.width) // 2, m + title.height + gap))
        if HUD_SPLASH_OFFSET is not None:
            cx = HUD_SPLASH_OFFSET[0] / self.mpp
            cy = -HUD_SPLASH_OFFSET[1] / self.mpp
        else:
            # 自動: 左右は窓の真ん中、上下はバージョン表記の下端～通知の1段目の上端の真ん中 (他の部品と重ならない空き)
            wl, wt, wr, wb = self.window
            cx = (wl + wr) / 2.0
            top = (self.version.topleft[1] + self.version.size[1]) if self.version is not None else wt
            low = min(r.topleft[1] for r in self.row_geo) if self.row_geo else 0
            cy = (top + low) / 2.0 if low - top >= h else (wt + wb) / 2.0
            if self.table:
                cx, cy = 0.0, 0.0             # 0.1.60: 窓の真ん中 (十字線の上。起動の数秒だけ)
        self.splash = _Bag(img=img, size=img.size, topleft=(int(round(cx - w / 2.0)), int(round(cy - h / 2.0))))

    # ---- デバッグログ (操作インジゲータの上、左揃え) ----
    def _build_log(self):
        """
        ログの場所を取る。普通 (self.log) と大きく (self.log_large) の2つ。どちらも同じ場所に重ねて取り、片方だけ出す。
        行数ぶんの高さを最初から確保し (行が増えても板の大きさは変わらない)、
        文字の左端を操作インジゲータの部品の左端 (ゲージの枠線) にそろえ、下端をインジゲータの薄板の上に置く。
        HUD_LOG_LINES = None なら、上端がバージョン表記 (右上の端) の高さを越えない行数にする (大きくは行数が減る)。
        幅は HUD_LOG_WIDTH_PX (None = 通知の列の手前まで)。
        """
        self.log = None
        self.log_large = None
        self.logs = []
        if not HUD_LOG_ENABLED:
            return
        mult = self.mult.get('log', 1.0)
        ind = self.ind
        left = ind.topleft[0] + ind.content_pad
        ind_top = ind.topleft[1] + ind.content_pad - ind.panel_m      # インジゲータの薄板の上端
        panel_m = max(self.panel_m, int(round(4 * mult))) if (self.panel_on and HUD_LOG_PANEL) else 0
        glow_pad = hud_glow_pad() if HUD_LOG_GLOW else 0
        p = panel_m + glow_pad + 1
        gap = int(round(float(HUD_LOG_GAP_PX) * mult))
        bottom = ind_top - gap - panel_m
        # 自動の幅: 通知の列 (段の薄板) の左端の手前まで
        if self.row_geo:
            notice_left = min(r.topleft[0] for r in self.row_geo)
        else:
            notice_left = int(round((HUD_NOTICE_OFFSET[0]) / self.mpp))
        auto_w = notice_left - gap * 2 - panel_m - left
        if HUD_LOG_WIDTH_PX is None:
            text_w = auto_w
        else:
            text_w = int(round(float(HUD_LOG_WIDTH_PX) * mult))
        text_w = max(64, text_w)
        if self.version is not None:
            top_limit = self.version.topleft[1] + hud_glow_pad()       # バージョン表記の文字の上端あたり
        else:
            top_limit = None
        try:
            self.assets.fonts.font_for_char(u'\u3042', float(HUD_LOG_FONT_PX) * mult)    # 日本語のフォントを先に読んでおく
        except Exception:
            pass
        tbl = None
        if self.table and 'log' in HUD_PART_POS_DEG:
            # 0.1.60: 置き場所と大きさは配置表 (HUD_PART_POS_DEG['log'] が中心、HUD_LOG_SIZE_M が外形)
            tcx, tcy = self._deg2px(HUD_PART_POS_DEG['log'])
            tbl = (tcx, tcy, float(HUD_LOG_SIZE_M[0]) / self.mpp_real, float(HUD_LOG_SIZE_M[1]) / self.mpp_real)
        for scale in (1.0, max(0.5, float(HUD_LOG_LARGE_SCALE))):
            g = _Bag()
            g.font_px = max(4.0, float(HUD_LOG_FONT_PX) * mult * scale)
            g.pitch = max(4, int(round(g.font_px * float(HUD_LOG_LINE_PITCH))))
            g.text_w = text_w
            g.panel_m = panel_m
            g.glow_pad = glow_pad
            g.text_xy = (p, p)                    # 層の中で、1行目の左上
            if HUD_LOG_LINES is not None:
                n = int(round(int(HUD_LOG_LINES) / scale))
            elif top_limit is not None:
                n = int((bottom - top_limit + glow_pad) // g.pitch)
            else:
                n = int(8 / scale)
            g.n_lines = max(2, n)
            g.size = (g.text_w + 2 * p, g.n_lines * g.pitch + 2 * p)
            off = [float(v) for v in HUD_LOG_OFFSET_PX][:2]
            g.topleft = (int(left - p + round(off[0] * mult)), int(bottom - g.n_lines * g.pitch - p - round(off[1] * mult)))
            if tbl is not None:
                g.text_w = max(64, int(tbl[2] - 2 * p))
                n = int(HUD_LOG_LINES / scale) if HUD_LOG_LINES is not None else int((tbl[3] - 2 * p) // g.pitch)
                g.n_lines = max(2, n)
                g.size = (g.text_w + 2 * p, g.n_lines * g.pitch + 2 * p)
                g.topleft = (int(round(tbl[0] - g.size[0] / 2.0 + off[0] * mult)),
                             int(round(tbl[1] - g.size[1] / 2.0 - off[1] * mult)))
            self.logs.append(g)
        self.log, self.log_large = self.logs[0], self.logs[1]

    # ---- 板(窓) ----
    def _geos(self):
        extra = [x for x in [self.version] + list(self.logs) + [self.splash] if x is not None]
        return [self.ind] + self.texts + self.row_geo + extra

    def _build_window(self):
        rects = []
        for geo in self._geos():
            tl = geo.topleft
            sz = geo.size
            rects.append((tl[0], tl[1], tl[0] + sz[0], tl[1] + sz[1]))
        # 0.1.16: HUD の中心 = ふだん見える部品 (操作インジゲータ・ログ・デバッグ用でない通知の段) をまとめた四角の真ん中
        skip = tuple(str(v) for v in (HUD_CENTER_CORE_SKIP or ()))
        core = [self.ind] + list(self.logs)
        for i, g in enumerate(self.row_geo):
            rid = str(self.rows[i].get('id', '')) if i < len(self.rows) else ''
            if not (skip and rid.startswith(skip)):
                core.append(g)
        cr = [(g.topleft[0], g.topleft[1], g.topleft[0] + g.size[0], g.topleft[1] + g.size[1]) for g in core if g is not None]
        core_center = None
        if cr:
            core_center = ((min(r[0] for r in cr) + max(r[2] for r in cr)) / 2.0,
                           (min(r[1] for r in cr) + max(r[3] for r in cr)) / 2.0)
        if self.table:
            # 0.1.60: 板 (部品を並べる面) は基準点 (= 十字線) のまわりで上下左右とも対称 (ユーザーの前提)。
            # HUD_BOARD_BASE_M (と覗く窓) を最小に、部品 + 余白 (HUD_PLATE_MARGIN_PX) が入るまで広げる。HUD の中心も基準点。
            # 覗く窓 (clip_w x clip_h) は板の中心に置き、'far' / 'fakefar' の切り取りに使う (HudPlateOverlay._far_clip)。
            # デバッグ用・文字テスト用の段 (HUD_CENTER_CORE_SKIP) は板の大きさに数えない (数えると板が下と右へ大きく広がる)。
            # 出したときは CRUISE の下に積まれ、板からはみ出す分は切れる
            rects = [(g.topleft[0], g.topleft[1], g.topleft[0] + g.size[0], g.topleft[1] + g.size[1]) for g in core if g is not None]
            rects += [(g.topleft[0], g.topleft[1], g.topleft[0] + g.size[0], g.topleft[1] + g.size[1])
                      for g in [self.version, self.splash] + list(self.texts) if g is not None]
            mg = max(0, int(round(HUD_PLATE_MARGIN_PX * self.ss)))
            ws = float(HUD_WINDOW_SCALE)
            self.set_clip(ws, float(HUD_WINDOW_WIDTH_SCALE))
            hw = max(float(HUD_BOARD_BASE_M[0]) / 2.0 / self.mpp_real, self.clip_w / 2.0,
                     max(max(-r[0], r[2]) for r in rects) + mg)
            hh = max(float(HUD_BOARD_BASE_M[1]) / 2.0 / self.mpp_real, self.clip_h / 2.0,
                     max(max(-r[1], r[3]) for r in rects) + mg)
            hw, hh = int(math.ceil(hw)), int(math.ceil(hh))
            wl, wr, wt, wb = -hw, hw, -hh, hh
            core_center = (0.0, 0.0)
        elif HUD_PLATE_SIZE_M is None:
            mg = max(0, int(round(HUD_PLATE_MARGIN_PX * self.ss)))
            mx = mg + self.extra_margin_x
            wl = min(r[0] for r in rects) - mx
            wt = min(r[1] for r in rects) - mg
            wr = max(r[2] for r in rects) + mx
            wb = max(r[3] for r in rects) + mg
            if HUD_PLATE_CENTER_ON_CORE and core_center is not None:
                # 0.1.17: 窓を十字線 (HUD の中心) のまわりに対称に広げる。部品の位置は変えない
                ccx, ccy = int(round(core_center[0])), int(round(core_center[1]))
                hw = max(ccx - wl, wr - ccx)
                hh = max(ccy - wt, wb - ccy)
                wl, wr = ccx - hw, ccx + hw
                wt, wb = ccy - hh, ccy + hh
                core_center = (float(ccx), float(ccy))
        else:
            pw = max(8, int(round(HUD_PLATE_SIZE_M[0] / self.mpp)))
            ph = max(8, int(round(HUD_PLATE_SIZE_M[1] / self.mpp)))
            wl, wt = -(pw // 2), -(ph // 2)
            wr, wb = wl + pw, wt + ph
        self.window = (wl, wt, wr, wb)
        self.plate_w = wr - wl
        self.plate_h = wb - wt
        if not self.table:
            self.clip_w, self.clip_h = self.plate_w, self.plate_h      # 0.1.59 まで: 覗く窓 = 板
        self.window_center = ((wl + wr) / 2.0, (wt + wb) / 2.0)
        self.core_center = core_center if core_center is not None else self.window_center
        for geo in self._geos():
            geo.base = (geo.topleft[0] - wl, geo.topleft[1] - wt)


def _hud_vrsystem():
    try:
        return _hud_vrsystem.vrsys
    except AttributeError:
        _hud_vrsystem.vrsys = openvr.VRSystem()
        return _hud_vrsystem.vrsys


class _HudCompositorWatch(object):
    """
    SteamVR の合成 (コンポジター) 自身が vsync に間に合っているかを見る (統計用)。
    合成が遅れる・作り直せないと、ゲームもオーバーレイも (HUD も板の縦線も) まとめてカクつく = こちらでは直せない。
    GetFrameTiming(1 フレーム前 = 確定した値) を描画スレッドのループごとに読み、新しいフレームだけ数える。
    """
    def __init__(self):
        self.ok = True
        self.last_index = None
        self.reset()

    def reset(self):
        self.frames = 0
        self.mispresented = 0        # 遅れて出した (vsync に間に合わなかった) 回数
        self.dropped = 0             # 新しい画面を作れず、前の画面をもう一度出した回数
        self.gpu_sum = 0.0           # 合成の GPU 時間 [ms]
        self.total_gpu_sum = 0.0     # ゲーム + 合成の GPU 時間 [ms]

    def poll(self):
        if not self.ok:
            return
        try:
            ft = self._fn
        except AttributeError:
            try:
                comp = openvr.VRCompositor()
                self._fn = comp.function_table.getFrameTiming
                self._t = openvr.Compositor_FrameTiming()
                self._t.m_nSize = openvr.sizeof(openvr.Compositor_FrameTiming)
            except Exception as e:
                self.ok = False
                print("[HUD Info] SteamVR の合成の統計は取れません: {}: {}".format(type(e).__name__, e))
                return
            ft = self._fn
        try:
            if not ft(openvr.byref(self._t), 1):
                return
        except Exception:
            self.ok = False
            return
        t = self._t
        idx = int(t.m_nFrameIndex)
        if idx == self.last_index:
            return
        self.last_index = idx
        self.frames += 1
        self.mispresented += 1 if int(t.m_nNumMisPresented) > 0 else 0
        self.dropped += 1 if int(t.m_nNumDroppedFrames) > 0 else 0
        self.gpu_sum += float(t.m_flCompositorRenderGpuMs)
        self.total_gpu_sum += float(t.m_flTotalRenderGpuMs)

    def text(self, dt):
        if not self.ok or self.frames <= 0:
            return ""
        n = float(self.frames)
        return " | SteamVR の合成: {:.0f}回/s, 遅れて出した {:.1f}回/s, 前の画面のまま {:.1f}回/s, GPU (全体 {:.1f}ms うち合成 {:.1f}ms)".format(
            n / dt, self.mispresented / dt, self.dropped / dt, self.total_gpu_sum / n, self.gpu_sum / n)


def _hud_vsync_count():
    """SteamVR の vsync の通し番号 (分からなければ None)。"""
    try:
        r = _hud_vrsystem().getTimeSinceLastVsync()
        if isinstance(r, tuple) and len(r) >= 3 and r[0]:
            return int(r[2])
    except Exception:
        pass
    return None


def hud_cycle_shift_switch_vsync():
    """HUD_LATE_SHIFT_SWITCH_VSYNC を 0→1→2→3→0 と変える (コンソールの V キー)。"""
    global HUD_LATE_SHIFT_SWITCH_VSYNC
    HUD_LATE_SHIFT_SWITCH_VSYNC = (int(HUD_LATE_SHIFT_SWITCH_VSYNC) + 1) % 4
    print("[HUD] ずらしの切り替えを、コピー完了から {} vsync 後に (HUD_LATE_SHIFT_SWITCH_VSYNC = {})".format(
        HUD_LATE_SHIFT_SWITCH_VSYNC, HUD_LATE_SHIFT_SWITCH_VSYNC))


def hud_toggle_shift_vsync_target():
    """HUD_LATE_SHIFT_VSYNC_TARGET を入/切 (コンソールの T キー)。"""
    global HUD_LATE_SHIFT_VSYNC_TARGET
    HUD_LATE_SHIFT_VSYNC_TARGET = not HUD_LATE_SHIFT_VSYNC_TARGET
    print("[HUD] ずらしの予測: {} (HUD_LATE_SHIFT_VSYNC_TARGET = {})".format(
        "次に合成される画面が光る時刻に合わせる" if HUD_LATE_SHIFT_VSYNC_TARGET else "常に一定時間先", HUD_LATE_SHIFT_VSYNC_TARGET))


def hud_toggle_dpad_log():
    """DPAD_DEBUG_LOG ([DPAD] の1行ログ) を入/切 (コンソールの O キー。JIT1)。VirtualDPad はこの変数を毎回見る。"""
    global DPAD_DEBUG_LOG
    DPAD_DEBUG_LOG = not DPAD_DEBUG_LOG
    print("[DPAD] 1行ログ: {}".format("出す" if DPAD_DEBUG_LOG else "止める"))


def hud_toggle_pose_thread():
    """HUD_POSE_THREAD を 切 → 姿勢だけ (True) → 全部 ('full') → 切 (コンソールの G キー。0.1.9 / 0.1.11)。"""
    global HUD_POSE_THREAD
    HUD_POSE_THREAD = True if not HUD_POSE_THREAD else ('full' if HUD_POSE_THREAD != 'full' else False)
    print("[HUD] 位置の計算: {}".format({
        False: "描く直前・ずらす直前にその場で計算 (通常)",
        True: "頭の姿勢の予測だけ別スレッド (描く側は代入された姿勢から計算)",
        'full': "全部別スレッド (写し方・拡大縮小・ずらし。描く側は代入された写し方を読むだけ)"}[HUD_POSE_THREAD]))


def hud_toggle_fixed_ref():
    """HUD_FIXED_REF を入/切 (コンソールの B キー。0.1.13)。"""
    global HUD_FIXED_REF
    HUD_FIXED_REF = not HUD_FIXED_REF
    print("[HUD] 基準の目で描く (HUD_FIXED_REF): {}".format(
        "入 (絵は基準の目の形のまま、頭の動きはずらしで直す)" if HUD_FIXED_REF else "切 (絵を今の頭の位置で描く。通常)"))


def hud_toggle_crosshair():
    """HUD_DEBUG_CROSSHAIR を入/切 (コンソールの U キー。0.1.13)。"""
    global HUD_DEBUG_CROSSHAIR
    HUD_DEBUG_CROSSHAIR = not HUD_DEBUG_CROSSHAIR
    print("[HUD] 基準の十字線: {}".format("出す" if HUD_DEBUG_CROSSHAIR else "隠す"))


def hud_toggle_late_shift():
    """HUD_LATE_SHIFT を入/切 (コンソールの K キー。JIT1)。切ると次の描画で遠いオーバーレイは元の位置に戻る。"""
    global HUD_LATE_SHIFT
    HUD_LATE_SHIFT = not HUD_LATE_SHIFT
    print("[HUD] ずらし (HUD_LATE_SHIFT): {}".format("入" if HUD_LATE_SHIFT else "切"))


def hud_cycle_texture_freeze():
    """HUD_TEXTURE_FREEZE_HZ を HUD_TEXTURE_FREEZE_STEPS の順に変える (コンソールの X キー。JIT1)。"""
    global HUD_TEXTURE_FREEZE_HZ
    steps = [float(v) for v in HUD_TEXTURE_FREEZE_STEPS] or [0.0]
    cur = float(HUD_TEXTURE_FREEZE_HZ or 0.0)
    i = steps.index(cur) if cur in steps else -1
    HUD_TEXTURE_FREEZE_HZ = steps[(i + 1) % len(steps)]
    if HUD_TEXTURE_FREEZE_HZ > 0.0:
        print("[HUD] 絵の描き直しを {:g} 回/秒に絞る (ずらしはそのまま。'fakefar' + ずらし入 のときだけ効く)".format(HUD_TEXTURE_FREEZE_HZ))
    else:
        print("[HUD] 絵の描き直し: 通常")


class _HudJitterCsv(object):
    """
    HUD 揺れ調査用の CSV (JIT1)。HUD の描画スレッドから row() で1行ずつためて、HUD_JITTER_CSV_FLUSH_SEC ごとにまとめて書く。
    start/stop はキーの処理 (Joystick.update のスレッド) から呼ばれるので、ためる所は lock で守る。
    """
    COLUMNS = ['t_ms', 'clock', 'event', 'vsync', 'pose_age_ms', 'gpu_wait_ms', 'since_submit_ms',
               'ref_x_mm', 'ref_y_mm', 'eye_x_mm', 'eye_y_mm', 'dx_mm', 'dy_mm', 'lead_ms']

    def __init__(self):
        self._lock = threading.Lock()
        self._f = None
        self._buf = []
        self._t0 = 0.0
        self._t_flush = 0.0
        self.path = None

    @property
    def on(self):
        return self._f is not None

    def start(self):
        if self._f is not None:
            return
        try:
            d = HUD_JITTER_CSV_DIR or os.path.dirname(os.path.abspath(__file__))
            self.path = os.path.join(d, time.strftime('hud_jitter_%Y%m%d_%H%M%S.csv'))
            f = open(self.path, 'w')
            f.write(','.join(self.COLUMNS) + '\n')
            with self._lock:
                self._buf = []
                self._t0 = time.time()
                self._t_flush = self._t0
                self._f = f
            print("[HUD] 調査用 CSV の記録を始めました: {}".format(self.path))
        except Exception as e:
            self._f = None
            print("[HUD Error] 調査用 CSV を開けません: {}: {}".format(type(e).__name__, e))

    def stop(self):
        with self._lock:
            f, self._f = self._f, None
            buf, self._buf = self._buf, []
        if f is None:
            return
        try:
            f.write(''.join(buf))
            f.close()
            print("[HUD] 調査用 CSV の記録を止めました: {}".format(self.path))
        except Exception as e:
            print("[HUD Error] 調査用 CSV を書けません: {}: {}".format(type(e).__name__, e))

    def row(self, event, **kw):
        """1行ためる。kw の名前は COLUMNS の名前 (無いものは空欄)。数値は小数3桁。"""
        if self._f is None:
            return
        now = time.time()
        kw['t_ms'] = (now - self._t0) * 1000.0
        kw['clock'] = time.strftime('%H:%M:%S', time.localtime(now)) + '.{:03d}'.format(int((now % 1.0) * 1000.0))
        kw['event'] = event
        if 'vsync' not in kw:
            kw['vsync'] = _hud_vsync_count()
        cells = []
        for c in self.COLUMNS:
            v = kw.get(c)
            if v is None:
                cells.append('')
            elif isinstance(v, float):
                cells.append('{:.3f}'.format(v))
            else:
                cells.append(str(v))
        line = ','.join(cells) + '\n'
        with self._lock:
            if self._f is None:
                return
            self._buf.append(line)
            if now - self._t_flush < float(HUD_JITTER_CSV_FLUSH_SEC):
                return
            self._t_flush = now
            buf, self._buf = self._buf, []
            try:
                self._f.write(''.join(buf))
            except Exception as e:
                print("[HUD Error] 調査用 CSV を書けません: {}: {}".format(type(e).__name__, e))


HUD_JITTER_CSV = _HudJitterCsv()
atexit.register(HUD_JITTER_CSV.stop)


def hud_toggle_jitter_csv():
    """調査用 CSV の記録を始める / 止める (コンソールの J キー。JIT1)。"""
    if HUD_JITTER_CSV.on:
        HUD_JITTER_CSV.stop()
    else:
        HUD_JITTER_CSV.start()


def _hud_display_timing():
    """(1フレームの秒数, vsync から光るまでの秒数)。1回だけ SteamVR に聞いて覚える。"""
    try:
        return _hud_display_timing.cache
    except AttributeError:
        pass
    vrsys = _hud_vrsystem()

    def prop(p, default):
        try:
            r = vrsys.getFloatTrackedDeviceProperty(openvr.k_unTrackedDeviceIndex_Hmd, p)
            v = r[0] if isinstance(r, tuple) else r          # 旧版は (値, エラー) を返す
            v = float(v)
            return v if v > 0 else default
        except Exception:
            return default
    hz = prop(openvr.Prop_DisplayFrequency_Float, 90.0)
    photons = prop(openvr.Prop_SecondsFromVsyncToPhotons_Float, 0.011)
    _hud_display_timing.cache = (1.0 / max(30.0, hz), min(0.05, photons))
    return _hud_display_timing.cache


def hud_auto_predict_sec():
    """
    「今描いた HUD が実際に目に見える瞬間」までの秒数。その瞬間の頭の位置で描けば、頭を振っても HUD が遅れて見えにくい。
    = (次の vsync まで) + (vsync から光るまで) + HUD_DEPTH_PREDICT_EXTRA_SEC
    """
    frame, photons = _hud_display_timing()
    since = 0.0
    try:
        r = _hud_vrsystem().getTimeSinceLastVsync()
        if isinstance(r, tuple) and r[0]:
            since = float(r[1])
    except Exception:
        pass
    to_vsync = frame - (since % frame)
    return max(0.0, min(0.1, to_vsync + photons + float(HUD_DEPTH_PREDICT_EXTRA_SEC)))


def _hud_fine_timer():
    """Windows の sleep を 1ms 単位にする (既定だと最大 15ms ずれ、描くタイミングがばらつく)。"""
    try:
        import ctypes
        ctypes.windll.winmm.timeBeginPeriod(1)
    except Exception:
        pass


def _hud_raise_thread_priority():
    """今のスレッドの優先度を上げ (Windows: THREAD_PRIORITY_HIGHEST)、Python のスレッド切り替えを 1ms ごとにする。"""
    import sys
    try:
        if sys.getswitchinterval() > 0.001:
            sys.setswitchinterval(0.001)
    except Exception:
        pass
    if os.name != 'nt':
        return
    try:
        import ctypes
        k32 = ctypes.windll.kernel32
        k32.SetThreadPriority(k32.GetCurrentThread(), 2)
        print("[HUD] 描画スレッドの優先度を上げました")
    except Exception as e:
        print("[HUD Warning] 描画スレッドの優先度を上げられません: {}: {}".format(type(e).__name__, e))


def _hud_wait_next_frame():
    """次の vsync の少し後まで待つ。画面の更新1回につき HUD を1回描くため。分からなければ HUD_MAX_FPS で待つ。"""
    try:
        frame, _ = _hud_display_timing()
        r = _hud_vrsystem().getTimeSinceLastVsync()
        if isinstance(r, tuple) and r[0]:
            since = float(r[1]) % frame
            wait = frame - since + float(HUD_RENDER_AFTER_VSYNC_SEC)
            if wait > frame:
                wait -= frame
            time.sleep(max(0.0005, wait))
            return
    except Exception:
        pass
    time.sleep(1.0 / max(10.0, float(HUD_MAX_FPS)))


def _hud_pose_from_matrix(m):
    pos = (m[0][3], m[1][3], m[2][3])
    rot = tuple(tuple(m[i][j] for j in range(3)) for i in range(3))
    return pos, rot


def _hud_m34(m):
    """HmdMatrix34_t → ((r00..r22), (tx, ty, tz)) の Python の値。"""
    return (tuple(tuple(float(m[i][j]) for j in range(3)) for i in range(3)),
            (float(m[0][3]), float(m[1][3]), float(m[2][3])))


def _hud_apply_inv(tf, pos, rot):
    """剛体変換 tf = (R, t) の逆を、姿勢 (pos, rot) に掛ける: R^T (pos - t), R^T rot。"""
    R, tr = tf
    d = [pos[i] - tr[i] for i in range(3)]
    p2 = tuple(sum(R[k][i] * d[k] for k in range(3)) for i in range(3))
    r2 = tuple(tuple(sum(R[k][i] * rot[k][j] for k in range(3)) for j in range(3)) for i in range(3))
    return p2, r2


def _hud_apply(tf, pos, rot):
    """剛体変換 tf = (R, t) を姿勢 (pos, rot) に掛ける: R pos + t, R rot。"""
    R, tr = tf
    p2 = tuple(sum(R[i][k] * pos[k] for k in range(3)) + tr[i] for i in range(3))
    r2 = tuple(tuple(sum(R[i][k] * rot[k][j] for k in range(3)) for j in range(3)) for i in range(3))
    return p2, r2


class _HudPoseReader(object):
    """
    頭の位置を読む。HUD_POSE_SOURCE = 'game' なら、ゲーム (シーンアプリ) が今描いている画面の頭の位置
    (IVRCompositor::GetLastPoseForTrackedDeviceIndex の描画用の姿勢) を使う。
    ゲームの FPS が低いと、景色は「ゲームが描いたときの頭の位置」で見え、SteamVR / Virtual Desktop は向きしか補正しない。
    HUD もそれと同じ頭の位置で描けば、景色 (コックピット) と HUD がずれない。
    取れない・0.25 秒以上変わらない (ゲームが止まっている) ときは予測した位置を使う。
    """
    MAX_DIFF_M = 0.5         # 予測した位置とこれ以上離れていたら、変換がおかしいとみなす
    BAD_FRAMES = 30          # その状態がゲームのフレームでこれだけ続いたら予測に切り替える
    XFORM_REFRESH_SEC = 0.0  # 座標の変換を取り直す間隔。0 = 毎回 (プレイスペースムーバーなどで動き続けるため)

    def __init__(self):
        self.comp = None
        self.comp_failed = False
        self._xf = None
        self._xf_time = -1e9
        self._bad_reported = False
        self._bad = 0
        self.frames = 0
        self.last_key = None
        self.last_change = 0.0
        self.source = None        # 実際に使っている方 ('game' / 'predict')

    def _game(self):
        if self.comp_failed:
            return None
        try:
            if self.comp is None:
                self.comp = openvr.VRCompositor()
            r = self.comp.getLastPoseForTrackedDeviceIndex(openvr.k_unTrackedDeviceIndex_Hmd)
            if len(r) == 3:
                result, pose = r[0], r[1]          # 同梱の旧版 (1.0.0701): (結果, 描画用の姿勢, ゲーム用の姿勢)
            else:
                result, pose = 0, r[0]             # 新しい版 (2.x): (描画用の姿勢, ゲーム用の姿勢)。失敗は例外
            if result != 0 or not pose.bPoseIsValid:
                return None
            pos, rot = _hud_pose_from_matrix(pose.mDeviceToAbsoluteTracking.m)
            out = self._to_seated(pos, rot)
            self._fails = 0
            return out
        except Exception as e:
            self._fails = getattr(self, '_fails', 0) + 1
            self._xf = None
            if self._fails >= 5:          # 続けて失敗するなら、あきらめて予測だけを使う
                self.comp_failed = True
                print("[HUD Warning] ゲームの頭の位置を読めません ({}: {}) -> 予測を使います".format(type(e).__name__, e))
            return None

    def _to_seated(self, pos, rot):
        """
        ゲームの姿勢は、ゲームが使う座標 (VRChat なら立って使う座標 = 床が基準) で返ってくる。
        HUD は座って使う座標 (着座位置が基準) なので変換する。
        """
        now = time.time()
        if self._xf is None or now - self._xf_time > self.XFORM_REFRESH_SEC:
            self._xf_time = now
            vrsys = _hud_vrsystem()
            space = int(self.comp.getTrackingSpace())
            seated = _hud_m34(vrsys.getSeatedZeroPoseToStandingAbsoluteTrackingPose().m)   # 着座 → 立ち
            raw = None
            if space == int(openvr.TrackingUniverseRawAndUncalibrated):
                raw = _hud_m34(vrsys.getRawZeroPoseToStandingAbsoluteTrackingPose().m)      # 生 → 立ち
            self._xf = (space, seated, raw)
        space, seated, raw = self._xf
        if space == int(openvr.TrackingUniverseSeated):
            return pos, rot
        if raw is not None:
            pos, rot = _hud_apply(raw, pos, rot)          # 生 → 立ち
        return _hud_apply_inv(seated, pos, rot)          # 立ち → 着座

    def read(self, predict_sec):
        """
        'game' のときは、取れる限りゲームの姿勢を使い続ける (予測との行き来は、そのたびに HUD が跳ぶので避ける)。
        ゲームが止まっていても (読み込み中など)、画面もその姿勢のまま止まっているので、同じ姿勢で描くのが正しい。
        予測に切り替えるのは、姿勢が取れない・HUD_GAME_POSE_STALE_SEC 以上変わらない (ゲームがない)・
        座標の変換が明らかにおかしい状態が続いたとき だけ。
        """
        if str(HUD_POSE_SOURCE) in ('game', 'hybrid'):
            g = self._game()
            now = time.time()
            if g is not None:
                key = g[0] + g[1][0]
                if key != self.last_key:
                    self.last_key = key
                    self.last_change = now
                    self.frames += 1          # 気づいたゲームのフレームの数 (統計用)
                    # 念のため: 予測した位置と大きく離れた状態が続くなら (座標の変換がおかしい) 使わない
                    #   (新しいフレームのときだけ確かめる。一瞬の食い違いでは切り替えない)
                    try:
                        p = _read_head_pose(predict_sec)
                        diff = math.sqrt(sum((g[0][i] - p[0][i]) ** 2 for i in range(3))) if p else 0.0
                    except Exception:
                        diff = 0.0
                    self._bad = self._bad + 1 if diff > self.MAX_DIFF_M else 0
                    if self._bad == self.BAD_FRAMES and not self._bad_reported:
                        self._bad_reported = True
                        print("[HUD Warning] ゲームの頭の位置が予測と {:.2f}m 違う状態が続いています (座標が合わない) -> 予測を使います".format(diff))
                if self._bad < self.BAD_FRAMES and now - self.last_change < float(HUD_GAME_POSE_STALE_SEC):
                    self._report('game')
                    return g
        self._report('display' if str(HUD_POSE_SOURCE) == 'display' else 'predict')
        return _read_head_pose(predict_sec)

    def _report(self, src):
        if src != self.source:
            self.source = src
            print("[HUD] 頭の位置: {}".format({
                'game': "ゲームが描画に使った位置 (game)",
                'display': "最新の予測 (display: ゲームの姿勢は使わない)",
            }.get(src, "予測した位置 (predict)")))


_HUD_POSE = _HudPoseReader()


def hud_adjust_predict_extra(delta):
    """
    HUD_DEPTH_PREDICT_EXTRA_SEC を実行中に変える (コンソールの [ / ] キーで 2ms ずつ、\\ キーで 0 に戻す)。
    SteamVR が HUD の絵を読む時刻が想定とずれていると、頭を動かしたとき仮想 far の位置合わせが
    vsync ごとに段差になって見える。そのときは、揺れが一番小さくなる値を探して [CONFIG] に書く。
    """
    global HUD_DEPTH_PREDICT_EXTRA_SEC
    if delta is None:
        HUD_DEPTH_PREDICT_EXTRA_SEC = 0.0
    else:
        HUD_DEPTH_PREDICT_EXTRA_SEC = round(float(HUD_DEPTH_PREDICT_EXTRA_SEC) + delta, 4)
    try:
        frame, _ = _hud_display_timing()
        fr = " (1フレーム = {:.1f}ms)".format(frame * 1000.0)
    except Exception:
        fr = ""
    print("[HUD] 予測に足す時間 HUD_DEPTH_PREDICT_EXTRA_SEC = {:+.3f} 秒{}".format(HUD_DEPTH_PREDICT_EXTRA_SEC, fr))
    if HUD_DISPLAY_CONTINUOUS and str(HUD_POSE_SOURCE) == 'display':
        try:
            frame, photons = _hud_display_timing()
            base = float(HUD_DISPLAY_PREDICT_SEC) if HUD_DISPLAY_PREDICT_SEC is not None else 0.5 * frame + photons
            print("[HUD]   → 'display' の先読み = {:.1f}ms".format(1000.0 * max(0.0, base + HUD_DEPTH_PREDICT_EXTRA_SEC)))
        except Exception:
            pass


def hud_tracking_diagnose(seconds=3.0):
    """
    頭の姿勢がどう届いているかを測ってコンソールに出す (コンソールの D キー。別スレッドで動く)。
      ・ドライバーから新しい姿勢が届く回数 [回/秒] (先読みなしで読んだ値が変わった回数)
      ・ドライバーが送ってくる速度の大きさ (0 なら先読みが効かない)
      ・先読み 50ms と 0ms の位置の差 (頭を動かしているのに 0 なら先読みが効いていない)
    測っている間は、頭をゆっくり左右に動かし続けること。
    """
    def run():
        try:
            vrsys = _hud_vrsystem()

            def pose(pred):
                try:
                    ps = vrsys.getDeviceToAbsoluteTrackingPose(openvr.TrackingUniverseSeated, pred, 1)
                except TypeError:
                    ps = (openvr.TrackedDevicePose_t * 1)()
                    vrsys.getDeviceToAbsoluteTrackingPose(openvr.TrackingUniverseSeated, pred, ps)
                return ps[0]
            print("[HUD 診断] {:.1f} 秒間測ります。頭をゆっくり左右に動かし続けてください".format(seconds))
            t0 = time.time()
            last = None
            changes = 0
            reads = 0
            vel_sum = 0.0
            diff_sum = 0.0
            moving = 0.0
            while time.time() - t0 < seconds:
                p0 = pose(0.0)
                p50 = pose(0.05)
                m0 = p0.mDeviceToAbsoluteTracking.m
                pos0 = (m0[0][3], m0[1][3], m0[2][3])
                m5 = p50.mDeviceToAbsoluteTracking.m
                pos5 = (m5[0][3], m5[1][3], m5[2][3])
                v = p0.vVelocity.v
                vel = math.sqrt(v[0] ** 2 + v[1] ** 2 + v[2] ** 2)
                reads += 1
                if last is not None and pos0 != last:
                    changes += 1
                    moving += math.sqrt(sum((pos0[i] - last[i]) ** 2 for i in range(3)))
                last = pos0
                vel_sum += vel
                diff_sum += math.sqrt(sum((pos5[i] - pos0[i]) ** 2 for i in range(3)))
                time.sleep(0.0005)
            dt = time.time() - t0
            n = max(1, reads)
            print("[HUD 診断] 新しい姿勢が届いた回数 {:.0f} 回/秒 (読んだ回数 {:.0f} 回/秒) | 頭の移動 合計 {:.3f}m".format(
                changes / dt, reads / dt, moving))
            print("[HUD 診断] ドライバーの速度 平均 {:.3f} m/s | 先読み 50ms と 0ms の位置の差 平均 {:.1f} mm".format(
                vel_sum / n, 1000.0 * diff_sum / n))
            if moving > 0.01 and diff_sum / n < 0.0005:
                print("[HUD 診断] → 頭は動いているのに先読みで位置が変わりません。ドライバーが速度を送っていないため、"
                      "先読み (HUD_DEPTH_PREDICT_*) は効きません")
        except Exception as e:
            print("[HUD 診断] 測れませんでした: {}: {}".format(type(e).__name__, e))
    th = threading.Thread(target=run, name='hud_diag')
    th.daemon = True
    th.start()


def _read_head_pose(predict_sec=0.0):
    """
    頭(HMD)の 位置 (x, y, z) [m] と 向き (3x3 行列) をシート座標で返す。取れなければ None。
    predict_sec = None なら hud_auto_predict_sec() で先読みする。
    """
    vrsys = _hud_vrsystem()
    if predict_sec is None:
        predict_sec = hud_auto_predict_sec()
    try:
        poses = vrsys.getDeviceToAbsoluteTrackingPose(openvr.TrackingUniverseSeated, predict_sec, 1)    # 同梱の旧版 (1.0.0701)
    except TypeError:
        poses = (openvr.TrackedDevicePose_t * 1)()                                                       # 新しい版 (2.x)
        vrsys.getDeviceToAbsoluteTrackingPose(openvr.TrackingUniverseSeated, predict_sec, poses)
    pose = poses[0]
    if not pose.bPoseIsValid:
        return None
    m = pose.mDeviceToAbsoluteTracking.m
    pos = (m[0][3], m[1][3], m[2][3])
    rot = tuple(tuple(m[i][j] for j in range(3)) for i in range(3))
    return pos, rot


def _read_eye_offsets():
    """頭の中心から 左目・右目 までのずれ (頭の座標, [m])。"""
    vrsys = _hud_vrsystem()
    out = []
    for eye in (openvr.Eye_Left, openvr.Eye_Right):
        m = vrsys.getEyeToHeadTransform(eye).m
        out.append((m[0][3], m[1][3], m[2][3]))
    return out


class HudDepth(object):
    """
    奥行き(視差)専用の計算。描画も OpenVR の表示も知らない。板(オーバーレイ)は動かさず、
    「板の上で HUD の絵をどれだけ拡大し、どこへずらして描くか」= 写し方 (s, ox, oy) を目ごとに返す。
        板の上の点 c (シート座標 x, y [m])  →  s * c + (ox, oy)  に描く

    考え方 (光学照準器 / SACC の HUD と同じ。SACC は HUD の記号を本当に遠くに置き、
            ガラス面のステンシルで切り抜いている。ここでは同じ見え方を、目ごとの描き直しで作る):
      ・HUD の絵は、基準の目 E0 から見て板とぴったり重なる「虚像」として、板より distance 奥にある。
      ・目 E (左目・右目それぞれ) と虚像を結ぶ線が板を通る点に描く。左右の目で描く位置が違うので
        両目の寄り具合も虚像の距離に合い、本当に遠くに見える (HUD_STEREO)。
      ・keep_size=True : 虚像は頭から前後に一定の距離を保つ → 近づいても離れても見た目の大きさは一定。
                          左右上下は空間に固定なので、頭を動かすと視差が出る。
        keep_size=False: 虚像は空間に固定 (普通の物体と同じ)。
      ・E0 は「HUD の基準点 (HUD_PLATE_POS) + HUD_DEPTH_EYE_OFFSET」で固定 (両目の真ん中)。
      ・目が板を越えたら、clamp_near=False なら前の絵のまま止める。True なら最小距離に押さえる。
    """
    NEAR_LIMIT = 0.05       # 目と板の距離がこれ未満なら「板を越えた」とみなす [m]
    CLAMP_DIST = 0.15       # clamp_near=True のときに押さえる最小距離 [m]
    DEFAULT_IPD = 0.063
    EYE_REFRESH_SEC = 2.0   # 目の間隔 (IPD) を取り直す間隔

    def __init__(self, enabled, distance_m, keep_size, eye_offset, clamp_near=False, predict_sec=0.0,
                 head_getter=None, eye_getter=None, ipd=None):
        self.enabled = bool(enabled)
        self.distance = max(0.0, float(distance_m))
        self.keep_size = bool(keep_size)
        self.eye_offset = tuple(float(v) for v in eye_offset)
        self.clamp_near = bool(clamp_near)
        self.predict = None if predict_sec is None else float(predict_sec)   # None = 自動
        self._get = head_getter or (lambda: _HUD_POSE.read(self.predict))
        self._get_eyes = eye_getter or _read_eye_offsets
        self.ipd = ipd
        self.head = None
        self.rot = ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0))
        self.eye_local = [(-self.DEFAULT_IPD / 2.0, 0.0, 0.0), (self.DEFAULT_IPD / 2.0, 0.0, 0.0)]
        self._eye_time = -1e9
        self._fails = 0
        self._dead = False

    def is_active(self):
        return self.enabled and not self._dead

    def set_distance(self, meters):
        self.distance = max(0.0, float(meters))

    def update(self):
        """頭の位置・向きを読む。5回続けて失敗したら奥行き表示を止める (HUD 自体は表示を続ける)。"""
        if not self.is_active():
            return
        try:
            p = self._get()
            self._fails = 0
        except Exception as e:
            p = None
            self._fails += 1
            if self._fails == 5:
                print("[HUD Warning] 頭の位置を読めません (奥行き表示を止めます): {}: {}".format(type(e).__name__, e))
                self._dead = True
        if p is None:
            return
        if len(p) == 2:
            pos, rot = p
        else:
            pos, rot = p, None                           # 位置だけ (テスト用)
        if all(v == v and abs(v) < 1e6 for v in pos):
            self.head = (float(pos[0]), float(pos[1]), float(pos[2]))
            if rot is not None:
                self.rot = rot
        self._refresh_eyes()

    def _refresh_eyes(self):
        now = time.time()
        if now - self._eye_time < self.EYE_REFRESH_SEC:
            return
        self._eye_time = now
        if self.ipd is not None:
            h = float(self.ipd) / 2.0
            self.eye_local = [(-h, 0.0, 0.0), (h, 0.0, 0.0)]
            return
        try:
            eyes = self._get_eyes()
            if eyes and 0.04 < abs(eyes[1][0] - eyes[0][0]) < 0.09:
                self.eye_local = [tuple(float(v) for v in e) for e in eyes]
        except Exception:
            pass

    def eye_positions(self, stereo):
        """目の位置 (シート座標)。stereo=True なら [左目, 右目]、False なら [頭の中心]。"""
        if self.head is None:
            return None
        return self.eyes_from(self.head, self.rot, stereo)

    def eyes_from(self, head, rot, stereo):
        """頭の位置・向きから目の位置を出す (eye_positions と同じ計算を、好きな姿勢で)。"""
        if not stereo:
            return [tuple(head)]
        R, h = rot, head
        out = []
        for e in self.eye_local:
            out.append(tuple(h[i] + R[i][0] * e[0] + R[i][1] * e[1] + R[i][2] * e[2] for i in range(3)))
        return out

    def ipd_now(self):
        e = self.eye_local
        return math.sqrt(sum((e[1][i] - e[0][i]) ** 2 for i in range(3)))

    def offset_from(self, ref_point):
        """今の頭の位置を、HUD の基準点からの (右, 上, 手前) [m] で返す (HUD_DEPTH_EYE_OFFSET に書く値)。"""
        if self.head is None:
            return None
        return tuple(self.head[i] - ref_point[i] for i in range(3))

    def mapping(self, ref_point, eye):
        """
        目 eye から見た写し方 (s, ox, oy) を返す。None = 目が板を越えたので前の絵のまま。
        ref_point = HUD の基準点 (x, y, z) [m]。板の面は z = ref_point[2]。
        """
        rx, ry, pz = ref_point
        e0x, e0y = rx + self.eye_offset[0], ry + self.eye_offset[1]
        ez0 = max(self.eye_offset[2], self.NEAR_LIMIT)          # 基準の目から板まで
        ex, ey, ez_abs = eye
        ez = ez_abs - pz                                         # この目から板まで
        if ez < self.NEAR_LIMIT:
            if not self.clamp_near:
                return None
            ez = self.CLAMP_DIST
        big_d = ez0 + self.distance                              # 基準の目から虚像まで
        to_virtual = big_d if self.keep_size else ez + self.distance   # この目から虚像までの前後の距離
        f = ez / to_virtual                                      # 虚像 → 板 への縮め方
        s = f * big_d / ez0
        ox = ex * (1.0 - f) + f * e0x - s * e0x
        oy = ey * (1.0 - f) + f * e0y - s * e0y
        return (s, ox, oy)


class HudNoticeBoard(object):
    """
    システム通知インジゲータ専用 (描画を知らない)。段(row)ごとに
      ・どの信号 ('vbtn:22' など) が押されたら出すか ('on')
      ・消えるまでの残り時間 ('hold_sec')
      ・どんな状況で色を変えるか ('color_rules')
    を持ち、update() で「どの段が・何色で出ているか」を返す。信号は set_signals() で外から渡す。
    """

    def __init__(self, rows):
        self.rows = rows
        self._sig = {}
        n = len(rows)
        self._active = [False] * n
        self._until = [0.0] * n
        self._color = [None] * n

    def set_signals(self, mapping):
        for k, v in mapping.items():
            self._sig[k] = bool(v)

    def is_any(self, names):
        for n in names:
            if self._sig.get(n, False):
                return True
        return False

    def _resolve_color(self, row):
        if not row['uses_color']:
            return None
        for rule in row['color_rules']:
            if self.is_any(rule['when']):
                return rule['color']
        return row['color']

    def update(self, now):
        key = []
        for i, row in enumerate(self.rows):
            if self.is_any(row['on']):
                self._active[i] = True
                self._until[i] = now + row['hold_sec']
                self._color[i] = self._resolve_color(row)
            elif self._active[i] and now >= self._until[i]:
                self._active[i] = False
            key.append((self._active[i], self._color[i] if self._active[i] else None))
        return tuple(key)


class _HudLayer(object):
    """板の中の1つの部品(層)。絵と位置を覚えておき、変わったところだけ書き直す。"""

    def __init__(self, kind, size, base, index=None, static_img=None):
        self.kind = kind                 # 'indicator' / 'text' / 'row' / 'log'
        self.size = size
        self.base = base                 # 板の中での基準位置 (視差のずれを足す前)
        self.index = index
        self.static_img = static_img
        self.img = None
        self.rect = None                 # 今、板に描いている範囲
        self.state = None


class HudGLContext(object):
    """
    HUD 用の OpenGL 環境 (見えない glfw ウィンドウ1つ)。オーバーレイを何枚作っても共有する。
    使う側は acquire() で受け取り、終わったら release()。最後の release で片付ける。
    """
    _shared = None

    def __init__(self):
        import ctypes
        import glfw
        from OpenGL import GL
        self.ct, self.glfw, self.GL = ctypes, glfw, GL
        self.users = 0
        if not glfw.init():
            raise RuntimeError("glfw.init() failed")
        glfw.window_hint(glfw.VISIBLE, glfw.FALSE)
        self.win = glfw.create_window(64, 64, "hud_gl", None, None)
        if not self.win:
            glfw.terminate()
            raise RuntimeError("could not create GL context")
        glfw.make_context_current(self.win)

    @classmethod
    def acquire(cls):
        if cls._shared is None:
            cls._shared = HudGLContext()
        cls._shared.users += 1
        return cls._shared

    def make_current(self):
        self.glfw.make_context_current(self.win)

    def release(self):
        self.users -= 1
        if self.users <= 0 and HudGLContext._shared is self:
            HudGLContext._shared = None
            try:
                self.glfw.destroy_window(self.win)
                self.glfw.terminate()
            except Exception:
                pass


class HudGfx(object):
    """
    描画の裏方 (バックエンド) の決まりごと。HudPlateOverlay は GPU をこのメソッドだけで使う
    (OpenGL の関数を直接呼ばない)。D3D11 などを足すときは、これを継承したクラスを作り、
    HUD_GFX_BACKEND で選べるようにする (_hud_make_gfx)。

    座標の約束 (バックエンドによらない):
      - 画像 (PIL, RGBA, 上が先頭の行) をそのまま upload に渡す。上下の並べ替えはバックエンドの仕事。
      - 出力への描画座標は「板の px」(左上が原点、右+、下+、0..coord_w / 0..coord_h)。
      - 切り抜き (clip) は「その目の出力テクスチャの px」(左上原点) の (x0, y0, x1, y1)。
      - 出力テクスチャは目の数だけ横に並ぶ (左目 = 左半分)。set_eye(i) で描く目を選ぶ。
    テクスチャ・出力・フェンスは中身の分からない値 (ハンドル) として扱う。
    """
    name = 'base'
    texture_type = None            # openvr.TextureType_xxx (SteamVR に渡すときの種類)

    def make_current(self):
        """描くスレッドで使えるようにする (スレッドを移るとき)。"""

    def detach(self):
        """このスレッドから外す (別のスレッドに渡す前)。"""

    def close(self):
        raise NotImplementedError

    def new_texture(self, w, h, mipmap=False, lod_bias=None):
        """空の RGBA テクスチャ。mipmap=True なら縮小用の段 (HUD_MIPMAP_MAX_LEVEL まで)。lod_bias = 段を粗い側へ寄せる量。"""
        raise NotImplementedError

    def set_mipmap(self, tex, on):
        raise NotImplementedError

    def upload(self, tex, img, px, py, tex_h):
        """テクスチャ (高さ tex_h) の (px, py) [左上] に PIL 画像 img を書き込む。"""
        raise NotImplementedError

    def gen_mipmap(self, tex):
        raise NotImplementedError

    def delete_texture(self, tex):
        raise NotImplementedError

    def new_output(self, w, h):
        """描き込み先 (出力テクスチャ)。作れなければ例外。"""
        raise NotImplementedError

    def output_texture(self, out):
        """出力の、SteamVR に渡すテクスチャのハンドル (Texture_t.handle にする値)。"""
        raise NotImplementedError

    def delete_output(self, out):
        raise NotImplementedError

    def begin_output(self, out, coord_w, coord_h, pix_w, pix_h, n_eyes):
        """out に描き始める (透明で消す)。coord = 板の px の広さ、pix = 1つの目の出力の px。"""
        raise NotImplementedError

    def set_eye(self, i):
        raise NotImplementedError

    def draw_textured(self, tex, x0, y0, x1, y1, clip=None, blend=False):
        """tex 全体を板の px の四角 (x0, y0)-(x1, y1) に描く (混ぜずに上書き)。clip = 目の出力 px の切り抜き。
        (0.1.61) blend=True なら tex の不透明度で今の中身の上に重ねる (パネルにスティックの点 ◎ を重ねるため)。"""
        raise NotImplementedError

    def fill_rect(self, color, x0, y0, x1, y1):
        """color (0..255 の RGBA) で板の px の四角を塗る。"""
        raise NotImplementedError

    def end_output(self, out):
        """描き終わり (出力のミップマップもここで作る)。"""
        raise NotImplementedError

    def fence(self):
        """ここまでの GPU の仕事の後ろに目印を置き、GPU に送る。使えなければ None。"""
        return None

    def fence_done(self, token):
        """目印まで GPU が終わったか (待たない)。失敗も True (待ち続けないため)。"""
        return True

    def fence_delete(self, token):
        pass

    def finish(self):
        """GPU が全部終わるまで待つ。"""
        raise NotImplementedError

    def drain_errors(self):
        """溜まっているエラーの番号のリスト (SteamVR がこちらの環境で出したものを取り除く)。"""
        return []

    def submit(self, fn_texture, handle, texture_struct):
        """SteamVR の SetOverlayTexture を呼ぶ (ctypes の参照渡しはバックエンドの環境で)。"""
        return fn_texture(handle, openvr.byref(texture_struct))


class HudGfxOpenGL(HudGfx):
    """
    OpenGL (glfw の見えないウィンドウ + 固定機能の glBegin/glEnd)。今の既定。
    SteamVR へは TextureType_OpenGL で渡す。OpenGL の慣習どおりメモリの1行目 = 絵の下端 (FLIP_Y)。
    """
    name = 'opengl'
    FLIP_Y = True               # 表示が上下逆さまなら False にする

    def __init__(self):
        self.ctx = HudGLContext.acquire()
        self.GL = self.ctx.GL
        self.ctx.make_current()
        self.GL.glPixelStorei(self.GL.GL_UNPACK_ALIGNMENT, 1)
        self.texture_type = openvr.TextureType_OpenGL
        self._fence_ok = True
        self._cur = None             # 描いている出力 (fbo, tex, eye_w, eye_h)

    def make_current(self):
        self.ctx.make_current()

    def detach(self):
        self.ctx.glfw.make_context_current(None)

    def close(self):
        if self.ctx is not None:
            self.ctx.release()
            self.ctx = None

    def new_texture(self, w, h, mipmap=False, lod_bias=None):
        GL = self.GL
        tex = GL.glGenTextures(1)
        GL.glBindTexture(GL.GL_TEXTURE_2D, tex)
        mipmap = mipmap and int(HUD_MIPMAP_MAX_LEVEL) > 0
        GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_MIN_FILTER,
                           GL.GL_LINEAR_MIPMAP_LINEAR if mipmap else GL.GL_LINEAR)
        if mipmap:
            # 縮小しすぎてぼやけないよう、使う段の上限を決める
            GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_MAX_LEVEL, int(HUD_MIPMAP_MAX_LEVEL))
        GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_MAG_FILTER, GL.GL_LINEAR)
        GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_WRAP_S, GL.GL_CLAMP_TO_EDGE)
        GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_WRAP_T, GL.GL_CLAMP_TO_EDGE)
        GL.glTexImage2D(GL.GL_TEXTURE_2D, 0, GL.GL_RGBA8, w, h, 0, GL.GL_RGBA, GL.GL_UNSIGNED_BYTE, None)
        if lod_bias is not None:
            try:
                GL.glTexParameterf(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_LOD_BIAS, float(lod_bias))
            except Exception:
                pass
        return tex

    def set_mipmap(self, tex, on):
        GL = self.GL
        GL.glBindTexture(GL.GL_TEXTURE_2D, tex)
        GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_MIN_FILTER,
                           GL.GL_LINEAR_MIPMAP_LINEAR if on else GL.GL_LINEAR)

    def upload(self, tex, img, px, py, tex_h):
        GL = self.GL
        w, h = img.size
        if self.FLIP_Y:
            img = img.transpose(Image.FLIP_TOP_BOTTOM)
            py = tex_h - (py + h)
        GL.glBindTexture(GL.GL_TEXTURE_2D, tex)
        GL.glTexSubImage2D(GL.GL_TEXTURE_2D, 0, int(px), int(py), w, h,
                           GL.GL_RGBA, GL.GL_UNSIGNED_BYTE, img.tobytes())

    def gen_mipmap(self, tex):
        GL = self.GL
        GL.glBindTexture(GL.GL_TEXTURE_2D, tex)
        GL.glGenerateMipmap(GL.GL_TEXTURE_2D)

    def delete_texture(self, tex):
        if tex is not None:
            self.GL.glDeleteTextures([tex])

    def new_output(self, w, h):
        GL = self.GL
        tex = self.new_texture(w, h, mipmap=True)
        fbo = GL.glGenFramebuffers(1)
        GL.glBindFramebuffer(GL.GL_FRAMEBUFFER, fbo)
        GL.glFramebufferTexture2D(GL.GL_FRAMEBUFFER, GL.GL_COLOR_ATTACHMENT0, GL.GL_TEXTURE_2D, tex, 0)
        status = GL.glCheckFramebufferStatus(GL.GL_FRAMEBUFFER)
        GL.glBindFramebuffer(GL.GL_FRAMEBUFFER, 0)
        if status != GL.GL_FRAMEBUFFER_COMPLETE:
            try:
                GL.glDeleteFramebuffers(1, [fbo])
                GL.glDeleteTextures([tex])
            except Exception:
                pass
            raise RuntimeError("framebuffer status {}".format(status))
        return (fbo, tex)

    def output_texture(self, out):
        return out[1]

    def delete_output(self, out):
        if out is None:
            return
        self.GL.glDeleteFramebuffers(1, [out[0]])
        self.GL.glDeleteTextures([out[1]])

    def begin_output(self, out, coord_w, coord_h, pix_w, pix_h, n_eyes):
        GL = self.GL
        self._cur = (out, pix_w, pix_h)
        GL.glBindFramebuffer(GL.GL_FRAMEBUFFER, out[0])
        GL.glViewport(0, 0, pix_w * n_eyes, pix_h)
        GL.glDisable(GL.GL_BLEND)
        GL.glDisable(GL.GL_DEPTH_TEST)
        GL.glClearColor(0.0, 0.0, 0.0, 0.0)
        GL.glClear(GL.GL_COLOR_BUFFER_BIT)
        GL.glMatrixMode(GL.GL_PROJECTION)
        GL.glLoadIdentity()
        if self.FLIP_Y:
            GL.glOrtho(0, coord_w, coord_h, 0, -1, 1)     # 上から数える px。メモリの1行目が絵の下 (素材と同じ並び)
        else:
            GL.glOrtho(0, coord_w, 0, coord_h, -1, 1)
        GL.glMatrixMode(GL.GL_MODELVIEW)
        GL.glLoadIdentity()

    def set_eye(self, i):
        _, pw, ph = self._cur
        self._eye = i
        self.GL.glViewport(i * pw, 0, pw, ph)

    def draw_textured(self, tex, x0, y0, x1, y1, clip=None, blend=False):
        GL = self.GL
        _, pw, ph = self._cur
        if blend:                                   # 0.1.61: 不透明度で重ねる (出力の不透明度も足し合わせる)
            GL.glEnable(GL.GL_BLEND)
            try:
                GL.glBlendFuncSeparate(GL.GL_SRC_ALPHA, GL.GL_ONE_MINUS_SRC_ALPHA, GL.GL_ONE, GL.GL_ONE_MINUS_SRC_ALPHA)
            except Exception:
                GL.glBlendFunc(GL.GL_SRC_ALPHA, GL.GL_ONE_MINUS_SRC_ALPHA)
        if clip is not None:
            cx0, cy0, cx1, cy1 = clip
            if cx1 <= cx0 or cy1 <= cy0:
                return
            gy = (ph - cy1) if self.FLIP_Y else cy0
            GL.glEnable(GL.GL_SCISSOR_TEST)
            GL.glScissor(self._eye * pw + cx0, gy, cx1 - cx0, cy1 - cy0)
        vt, vb = (1.0, 0.0) if self.FLIP_Y else (0.0, 1.0)     # 絵の上端/下端のテクスチャ座標
        GL.glEnable(GL.GL_TEXTURE_2D)
        GL.glBindTexture(GL.GL_TEXTURE_2D, tex)
        GL.glTexEnvi(GL.GL_TEXTURE_ENV, GL.GL_TEXTURE_ENV_MODE, GL.GL_REPLACE)
        GL.glBegin(GL.GL_QUADS)
        GL.glTexCoord2f(0.0, vt)
        GL.glVertex2f(x0, y0)
        GL.glTexCoord2f(1.0, vt)
        GL.glVertex2f(x1, y0)
        GL.glTexCoord2f(1.0, vb)
        GL.glVertex2f(x1, y1)
        GL.glTexCoord2f(0.0, vb)
        GL.glVertex2f(x0, y1)
        GL.glEnd()
        GL.glDisable(GL.GL_TEXTURE_2D)
        if blend:
            GL.glDisable(GL.GL_BLEND)
        if clip is not None:
            GL.glDisable(GL.GL_SCISSOR_TEST)

    def fill_rect(self, color, x0, y0, x1, y1):
        GL = self.GL
        c = [v / 255.0 for v in color]
        GL.glColor4f(c[0], c[1], c[2], c[3] if len(c) > 3 else 1.0)
        GL.glBegin(GL.GL_QUADS)
        GL.glVertex2f(x0, y0)
        GL.glVertex2f(x1, y0)
        GL.glVertex2f(x1, y1)
        GL.glVertex2f(x0, y1)
        GL.glEnd()
        GL.glColor4f(1.0, 1.0, 1.0, 1.0)

    def end_output(self, out):
        GL = self.GL
        GL.glBindFramebuffer(GL.GL_FRAMEBUFFER, 0)
        self._cur = None
        # 出力テクスチャにもミップマップを付ける (SteamVR が縮小して表示するときに荒れにくくする)
        if int(HUD_MIPMAP_MAX_LEVEL) > 0:
            self.gen_mipmap(out[1])

    def fence(self):
        if not self._fence_ok:
            return None
        GL = self.GL
        try:
            f = GL.glFenceSync(GL.GL_SYNC_GPU_COMMANDS_COMPLETE, 0)
            GL.glFlush()
            return f or None
        except Exception:
            self._fence_ok = False
            return None

    def fence_done(self, token):
        GL = self.GL
        try:
            r = int(GL.glClientWaitSync(token, 0, 0))
            return r in (GL.GL_ALREADY_SIGNALED, GL.GL_CONDITION_SATISFIED, GL.GL_WAIT_FAILED)
        except Exception:
            return True

    def fence_delete(self, token):
        try:
            self.GL.glDeleteSync(token)
        except Exception:
            pass

    def finish(self):
        self.GL.glFinish()

    def drain_errors(self):
        codes = []
        for _ in range(8):
            try:
                c = self.GL.glGetError()
            except Exception:
                break
            if not c:
                break
            codes.append(int(c))
        return codes

    def submit(self, fn_texture, handle, texture_struct):
        return fn_texture(handle, self.ctx.ct.byref(texture_struct))


def _hud_make_gfx():
    """
    HUD_GFX_BACKEND の描画の裏方を作る。今は 'opengl' だけ (D3D11 を足すときはここに分岐を足す)。
    D3D11 を作るときのメモ (他の LLM 向け):
      - 目的: ゲームが GPU を使い切っていても HUD の描画が順番待ちしないよう、GPU の優先度を上げる
        (IDXGIDevice::SetGPUThreadPriority。OpenGL からは使えない)。効くかは実機で統計の「GPU 待ち」を見て確かめる。
      - SteamVR へは Texture_t.eType = TextureType_DirectX, handle = ID3D11Texture2D* (ctypes / comtypes で呼ぶ)。
      - 上下の並び: D3D は左上原点なので upload で反転しない。draw_textured/fill_rect は板の px (左上原点) のまま使える。
      - フェンス: ID3D11Query (D3D11_QUERY_EVENT) を End して Flush、GetData(DONOTFLUSH) で終わったか見る。
      - ミップマップ: GenerateMips (D3D11_RESOURCE_MISC_GENERATE_MIPS + RENDER_TARGET)。切り抜きは RSSetScissorRects。
      - 描く仕組み: 頂点4つの四角 + テクスチャ1枚のシェーダー (混ぜずに上書き) と、単色の四角のシェーダー。
      - 確かめ方: テストキットの g1 (出力 = 素材) / g3 の絵が OpenGL 版と1ピクセルも違わないこと。
    """
    name = str(HUD_GFX_BACKEND).lower()
    if name != 'opengl':
        print("[HUD Warning] HUD_GFX_BACKEND '{}' はまだありません -> 'opengl'".format(HUD_GFX_BACKEND))
    return HudGfxOpenGL()


class HudPlateOverlay(object):
    """
    1枚板のHUD (OpenGL 動的テクスチャ + SteamVR オーバーレイ1枚)。
    描画は2段階:
      1) 素材テクスチャ (tex_src, 板と同じ px): 部品(層)を PIL で合成し、変わった範囲だけ書き込む。
      2) 出力テクスチャ (tex_out, FBO): tex_src を「奥行きの写し方」(拡大・ずらし) で描き直し、
         デバッグ用の縦線を足す。SteamVR に渡すのはこちら。解像度は HUD_TEXTURE_SCALE 倍。
    板(オーバーレイ)の位置は動かさない。視差は 2) の描き直しだけで作る (他のオーバーレイに隠れない)。
    FBO が使えない環境では 1) をそのまま渡す (奥行き・解像度変更・縦線なし)。
    """
    MODES = ('fakefar', 'far', 'plate')     # 見せ方 (F キーはこの順に切り替える)
    PREMULTIPLY_ALPHA = False   # 透明部分の縁が暗い/明るい場合は True を試す

    def __init__(self, debug=False, head_getter=None, eye_getter=None):
        self.vroverlay = None
        self.debug = debug
        self.initialized = False
        self.x, self.y, self.z = (float(v) for v in HUD_PLATE_POS)
        self.center = 'eye' if str(HUD_CENTER) == 'eye' else 'low'          # 0.1.14: HUD の中心の位置
        self._center_adj = {'low': [float(v) for v in HUD_CENTER_LOW_ADJUST_M][:2],
                            'eye': [float(v) for v in HUD_CENTER_EYE_ADJUST_M][:2]}
        self._eye_fixed = None          # 0.1.47: H (RECENTER) で決めた基準の目 E0 (シート座標)。None = HUD_DEPTH_EYE_OFFSET のとおり
        self.position_profile = None    # 0.1.56: 位置を保存するプロファイルのパス (None = 全体の users/vc_user.json)
        self.ss = hud_ss()
        self.mpp_base = float(HUD_METERS_PER_PIXEL) / self.ss      # 内部の絵の 1px の実寸
        self.mpp = self.mpp_base * float(HUD_SCALE)       # 1px の実寸 (拡大縮小込み)
        # オーバーレイは役割ごとに分け、1つのオーバーレイには常に同じテクスチャだけを渡す
        # (途中で大きさの違うテクスチャに替えると、SteamVR が受け取るときに GL エラーになるため)
        self._h_frame = None            # 'plate' の HUD (板の位置。出力テクスチャ)
        self._h_edge = None             # 'far' のとき: 板の位置の縦線だけ (縦線テクスチャ)
        self._h_far = None              # 'far' のとき: 遠くに置く HUD (出力テクスチャ)
        self._h_main = None             # いま出力テクスチャを渡す先 (_h_far か _h_frame)
        self._gl_err_reported = False
        self._tex_edge = None           # 'far' のとき: 板の位置に出す縦線だけのテクスチャ
        self._gfx = None                # 描画の裏方 (HudGfx)。GPU はこれだけを通して使う
        self._tex = None
        self._tex_out = None
        self._fbo = None
        self._visible = True
        self._last_apply_time = 0.0
        self._last_debug_time = 0.0
        self._apply_count = 0
        self._error_count = 0
        self._min_interval = 1.0 / max(10.0, float(HUD_MAX_FPS))
        self._values = {}
        self._thread = None
        self._lock = threading.Lock()
        self._pending = None
        self._pending_force = False
        self._sync_frame = None         # 最後に見たゲームのフレーム (HUD_GAME_SYNC)
        self._pend = deque()            # 予約: (渡す時刻, 写し方, 気づいた時刻, 待つ vsync の数)
        self._shown_key = None          # いま画面に出ている (はずの) ゲームのフレームの写し方
        self._shown_dir = None          # 'hybrid': いま画面に出ているゲームのフレームの目の位置 (見える方向に使う)
        self._t_pose = None             # 頭の位置を読んだ時刻 (display)
        self._t_submitted = 0.0
        self._t_finish = 0.0
        self._lat_ema = None            # 頭の位置を読んでから渡し終わるまで (なめらかにした値)
        self._shift_ref = None          # HUD_LATE_SHIFT: 今見えている絵を作った目 (両目の真ん中)
        self._shift_ref_next = None     # 描いたがまだ渡していない絵の目
        self._shift_now = None          # 今ずらしている量 (dx, dy) [m]。None = ずらしていない
        self._shift_t = None            # 最後にずらしを更新した時刻
        self._comp_watch = None         # _HudCompositorWatch (統計を出している間だけ使う)
        self._shift_pend = deque()      # ずらしの基準の待ち行列 (SteamVR へのコピーと vsync を待っている絵)
        self._next_tick = 0.0
        self._game_dt = None            # ゲームの1フレームの時間 (なめらかにした値)
        self._last_detect = None
        self._stats_sec = float(HUD_STATS_SEC)
        self._stats_reset(time.time())
        self._mode_req = False          # F キー: 'far' と 'plate' の切り替えの予約 (描画スレッドで行う)
        self._row_img = {}
        self._bar_cache = {}
        self._log_wrap = {}             # ログの通し番号 -> 折り返した (行, 色) のリスト
        self._log_art = {}              # (行, 色) -> にじみ付きの絵
        self._splash_t0 = None          # 起動時の表示を始めた時刻 (最初の描画のとき)。show_splash() で出し直す
        self._map_key = None            # 前回 FBO に描いたときの写し方

        rows = list(HUD_NOTICE_ROWS)
        self.rows = hud_normalize_notice_rows(rows)
        self._eye_auto = HUD_DEPTH_EYE_OFFSET is None
        self.depth = HudDepth(HUD_DEPTH_ENABLED, HUD_DEPTH_DISTANCE_M, HUD_DEPTH_KEEP_SIZE, self._default_eye_offset(),
                              HUD_DEPTH_CLAMP_NEAR, HUD_DEPTH_PREDICT_SEC, head_getter, eye_getter, HUD_STEREO_IPD_M)
        self.stereo = bool(HUD_STEREO) and self.depth.enabled
        mode = str(HUD_DEPTH_MODE)
        if mode not in self.MODES:
            print("[HUD Warning] HUD_DEPTH_MODE '{}' は使えません -> 'fakefar'".format(mode))
            mode = 'fakefar'
        if mode != 'plate' and not (self.depth.enabled and self.depth.distance > 0):
            mode = 'plate'
        self.mode = mode
        self.far = mode != 'plate'          # 'far' と 'fakefar' は同じ仕組み (オーバーレイを置く距離だけが違う)
        self.assets = HudAssets()
        ss = self.ss
        self.layout = HudLayout(self.assets, self.rows, self.mpp_base,
                                size_mult={'indicator': ss, 'notice': ss, 'text': ss, 'log': ss},
                                extra_margin_x=self._stereo_margin_px())
        self.board = HudNoticeBoard(self.rows)
        self.plate_w = self.layout.plate_w
        self.plate_h = self.layout.plate_h
        ts = self._output_scale()
        self.out_w = max(8, int(round(self.plate_w * ts)))
        self.out_h = max(8, int(round(self.plate_h * ts)))
        self._src_dirty = True          # 素材テクスチャが変わった (ミップマップを作り直す)
        self._layers = self._make_layers()
        self._init_overlay()
        if self.initialized:
            self.update_hud_state(force=True)
            if HUD_THREADED:
                try:
                    self._start_thread()
                except Exception as e:
                    print("[HUD Warning] 専用スレッドを始められません ({}) -> 操縦の処理の中で描きます".format(e))
                    self._thread = None
                    self._gfx.make_current()

    def _output_scale(self):
        """
        出力テクスチャ / 内部の絵 の倍率。
        自動 (HUD_TEXTURE_SCALE = None) のときは、基準の目から見た板の幅がヘッドセットの画面で何 px になるかを計算し、
        その HUD_TEXTURE_OVERSAMPLE 倍にする。必要以上に大きいと SteamVR が縮小するときに荒れ、小さいとぼやける。
        """
        if HUD_TEXTURE_SCALE is not None:
            return _hud_clamp(float(HUD_TEXTURE_SCALE) / self.ss, 0.05, 2.0)
        try:
            vrsys = _hud_vrsystem()
            rw = vrsys.getRecommendedRenderTargetSize()[0]
            l, r, tp, bt = vrsys.getProjectionRaw(openvr.Eye_Left)
            px_per_tan = rw / float(abs(r - l))                    # 画面の中心付近で、tan 1 あたりの画素
            ez = max(0.2, self.depth.eye_offset[2])
            need = self.plate_w * self.mpp / ez * px_per_tan * float(HUD_TEXTURE_OVERSAMPLE)
            scale = _hud_clamp(need / float(self.plate_w), 0.1, 1.0)
            print("[HUD Info] texture auto: headset {}px/tan, plate {:.0f}px on screen -> x{:.2f}".format(
                int(px_per_tan), need / float(HUD_TEXTURE_OVERSAMPLE), scale))
            return scale
        except Exception as e:
            print("[HUD Warning] テクスチャの解像度を自動で決められません ({}) -> 1.0 相当".format(e))
            return 1.0 / self.ss

    def _default_eye_offset(self):
        """基準の目の位置 (HUD 基準点から)。HUD_DEPTH_EYE_OFFSET = None ならシート座標の原点。"""
        if HUD_DEPTH_EYE_OFFSET is None:
            return (-self.x, -self.y, -self.z)
        return tuple(float(v) for v in HUD_DEPTH_EYE_OFFSET)

    def _stereo_margin_px(self):
        """立体視で左右の目の絵が横へずれる量 [px] (窓をこの分だけ横に広げる)。"""
        if not self.stereo:
            return 0
        ipd = HUD_STEREO_IPD_M if HUD_STEREO_IPD_M else 0.068
        ez0 = max(self.depth.eye_offset[2], 0.05)
        d = max(0.0, float(HUD_DEPTH_DISTANCE_M))
        return int(math.ceil(ipd / 2.0 * d / (ez0 + d) / self.mpp))

    def _make_layers(self):
        lay = self.layout
        layers = [_HudLayer('indicator', lay.ind.size, lay.ind.base)]
        for t in lay.texts:
            layers.append(_HudLayer('text', t.size, t.base, static_img=t.img))
        for i, g in enumerate(lay.row_geo):
            layers.append(_HudLayer('row', g.size, g.base, index=i))
        if lay.version is not None:
            layers.append(_HudLayer('text', lay.version.size, lay.version.base, static_img=lay.version.img))
        for i, lg in enumerate(lay.logs):                 # 0 = 普通, 1 = 大きく (どちらか1つだけ出す)
            layers.append(_HudLayer('log', lg.size, lg.base, index=i))
        if lay.splash is not None:
            layers.append(_HudLayer('splash', lay.splash.size, lay.splash.base, static_img=lay.splash.img))
        return layers

    # ---------------------------------------------------------------- OpenGL / OpenVR の準備
    def _init_fbo(self):
        """出力 (描き込み先) を作る。失敗したら self._fbo = None のまま (素材テクスチャを直接渡す)。"""
        gfx = self._gfx
        try:
            out = gfx.new_output(self.out_w * self._n_eyes(), self.out_h)
            self._outs = [out]
            if HUD_OUTPUT_DOUBLE_BUFFER:
                # 2枚目 (同じ大きさ)。交互に描いて渡す
                try:
                    self._outs.append(gfx.new_output(self.out_w * self._n_eyes(), self.out_h))
                except Exception as e2:
                    print("[HUD Warning] 2枚目の出力テクスチャを作れません ({}) -> 1枚で続けます".format(e2))
            self._out_i = 0
            self._fbo = self._outs[0]                       # 「出力がある」印 (中身はバックエンドの値)
            self._tex_out = gfx.output_texture(self._fbo)
        except Exception as e:
            print("[HUD Warning] FBO が使えません ({}: {}) -> 奥行き表示・解像度変更・縦線なしで続けます".format(
                type(e).__name__, e))
            self._fbo = None
            self._tex_out = None
            self._outs = []
            self.depth.enabled = False
            self.stereo = False      # 出力テクスチャがないので、立体視も 'far' も使えない
            self.far = False
            self.mode = 'plate'
            try:      # 素材テクスチャを直接渡すので、ミップマップなしの設定に戻す
                gfx.set_mipmap(self._tex, False)
            except Exception:
                pass

    def _init_overlay(self):
        try:
            self._gfx = _hud_make_gfx()
            # 縮小したときのやわらかさ (ミップマップの段を少し粗い側へ寄せる)
            self._tex = self._gfx.new_texture(self.plate_w, self.plate_h, mipmap=True,
                                              lod_bias=max(0.0, float(HUD_SOFTNESS)))
            # 中身が未初期化のままにならないよう、まず全面を透明で埋める
            self._upload_region(Image.new('RGBA', (self.plate_w, self.plate_h), (0, 0, 0, 0)), 0, 0)
            self._init_fbo()

            self.vroverlay = openvr.IVROverlay()
            self._fn_transform = self.vroverlay.function_table.setOverlayTransformAbsolute
            self._fn_texture = self.vroverlay.function_table.setOverlayTexture
            self._tex_struct = openvr.Texture_t()
            self._tex_struct.handle = int(self._tex_out if self._fbo is not None else self._tex)
            self._tex_struct.eType = self._gfx.texture_type
            self._tex_struct.eColorSpace = openvr.ColorSpace_Auto

            result, h = self.vroverlay.createOverlay(b'steam_vr_joystick_hud_plate', b'HUD plate')
            if result != 0:
                raise RuntimeError("createOverlay(plate) failed with code {}".format(result))
            self._h_frame = h
            self._setup_hud_overlay(h, int(HUD_OVERLAY_SORT_ORDER))
            self._place()
            if self.far:
                self._init_far()
                self._h_main = self._h_far
            else:
                self._h_main = self._h_frame
            self._show_for_mode()

            self.initialized = True
            atexit.register(self.close)
            if self.center != 'low' or any(self._center_adj['low']):
                self.set_center(self.center, quiet=True)
            print("[HUD Info] HUD plate ready: {}x{}px (texture {}x{}{}), {} notice row(s), {} text item(s), depth {}".format(
                self.plate_w, self.plate_h, self.out_w if self._fbo else self.plate_w,
                self.out_h if self._fbo else self.plate_h, ' x2 stereo' if self.stereo else '',
                len(self.rows), len(self.layout.texts),
                '{:.2f}m {}'.format(self.depth.distance, self.mode if self.far else
                                    ('plate keep-size' if self.depth.keep_size else 'plate'))
                if self.depth.is_active() else 'off'))
            print("[HUD Info] 見せ方: " + self._mode_text() + "  (コンソールの F キーで切り替え)")
        except Exception as e:
            print("[HUD Error] HUD plate init failed ({}: {}) -> HUD は表示されません".format(type(e).__name__, e))
            self.close()
            self.initialized = False

    def plate_center(self):
        """板(窓)の中心の位置 [m]。"""
        wc = self.layout.window_center
        return (self.x + wc[0] * self.mpp, self.y - wc[1] * self.mpp, self.z)

    def get_mode(self):
        """今の見せ方 ('fakefar' / 'far' / 'plate')。"""
        return self.mode

    def set_mode(self, mode):
        """
        見せ方を切り替える ('fakefar' / 'far' / 'plate')。実際の切り替えは次の描画のとき (描画スレッドで行う)。
        後でコントローラーの設定画面などから呼ぶ想定。切り替えられないときは False を返す。
        """
        if mode not in self.MODES:
            print("[HUD] 見せ方 '{}' はありません ({})".format(mode, ' / '.join(self.MODES)))
            return False
        if not self.initialized:
            return False
        if mode != 'plate' and (self._fbo is None or not self.depth.enabled or self.depth.distance <= 0):
            print("[HUD] この設定では '{}' に切り替えられません (奥行き表示が無効か、出力テクスチャがない)".format(mode))
            return False
        self._mode_req = mode
        if self._thread is None:
            self.update_hud_state(force=True)
        return True

    def cycle_mode(self):
        """次の見せ方へ (fakefar → far → plate → fakefar ...)。コンソールの F キー。"""
        i = self.MODES.index(self.mode) if self.mode in self.MODES else -1
        return self.set_mode(self.MODES[(i + 1) % len(self.MODES)])

    def toggle_far(self):
        """(古い名前) cycle_mode と同じ。"""
        return self.cycle_mode()

    def _mode_text(self):
        names = {'fakefar': "'fakefar' (通常: 板の {:.2f}m 奥に置いて 20m 先に見せる)",
                 'far': "'far' (最高の見え方: 本当に {:.0f}m 奥に置く" + ("、窓で切り抜く)" if HUD_FAR_WINDOW_CLIP else "、頭の位置は使わない)"),
                 'plate': "'plate' (互換: 板の上で描き直す)"}
        if self.mode == 'fakefar':
            s = names['fakefar'].format(self._far_dist())
        elif self.mode == 'far':
            s = names['far'].format(self._far_dist())
        else:
            return names['plate']
        return s + " 揺れ: plate の約 {:.0f}%".format(100.0 * self._far_wobble_ratio())

    def _switch_mode(self):
        """
        描画スレッドの中で呼ぶ。'far' と 'fakefar' は同じオーバーレイを置き直すだけ、'plate' とは表示するオーバーレイを
        入れ替えるだけ (どのオーバーレイにも、いつも同じテクスチャを渡す)。
        """
        mode, self._mode_req = self._mode_req, False
        if not mode or mode == self.mode:
            return
        self.mode = mode
        self.far = mode != 'plate'
        if self.far:
            if self._h_far is None:
                self._init_far()
            self._place()              # 'far' と 'fakefar' で置く距離が違う
        self._h_main = self._h_far if self.far else self._h_frame
        self._show_for_mode()
        self._map_key = None
        print("[HUD] 見せ方: " + self._mode_text())
        print("[HUD] 描き方: {}".format(self._draw_mode_text()))
        self._next_tick = 0.0

    def _set_sort_order(self, handle, order):
        """
        描画順の番号を設定する。SteamVR は「番号の小さい順」に描き、番号が同じものだけ遠い順に描く。
        なので番号を大きくすれば、遠くに置いた HUD でも他のオーバーレイより上に描かれる。
        """
        try:
            err = self.vroverlay.setOverlaySortOrder(handle, order)
            if err:
                print("[HUD Warning] setOverlaySortOrder({}) error {}".format(order, err))
            got = self.vroverlay.getOverlaySortOrder(handle)
            got = got[-1] if isinstance(got, tuple) else got
            print("[HUD Info] overlay sort order = {}".format(got))
        except Exception as e:
            print("[HUD Warning] 描画順を設定できません: {}: {}".format(type(e).__name__, e))

    def _place(self):
        """板 (と 'far' の遠いオーバーレイ) をシート座標の決まった位置に置く。頭の動きでは動かさない。"""
        self._place_one(self._h_frame, self.plate_center(), self.plate_w * self.mpp)
        if self._h_edge is not None:
            self._place_one(self._h_edge, self.plate_center(), self._clip_size()[0])     # 0.1.60: 覗く窓のふち
            self._edge_aspect()
        if self._h_far is not None:
            fc, k = self._far_geom()
            self._place_one(self._h_far, fc, self.plate_w * self.mpp * k)

    def _edge_aspect(self):
        """0.1.60: ふちの線のオーバーレイの高さを覗く窓の高さに合わせる。OpenVR はオーバーレイの高さを「幅 x テクスチャの縦横比」で
        決めるので、横幅だけ変えると縦も伸びていた (ユーザーの報告 2026-12-03)。テクスチャは作り直さず (GL エラー 1281 を避ける)、
        テクセルの縦横比 (SetOverlayTexelAspect) で高さを合わせる。縦の線だけの絵なので、横に引き伸ばしても見た目は変わらない。"""
        wh = getattr(self, '_edge_tex_wh', None)
        if self._h_edge is None or wh is None:
            return
        cw, ch = self._clip_size()
        if cw <= 0 or ch <= 0:
            return
        try:
            self.vroverlay.setOverlayTexelAspect(self._h_edge, float(cw / ch) * float(wh[1]) / float(wh[0]))
        except Exception as e:
            print("[HUD Warning] ふちの線の縦横比を変えられません: {}".format(e))

    def _place_one(self, handle, center, width, tilt_deg=0.0):
        """(0.1.52) tilt_deg = 横の軸まわりの傾き [度]。プラスで上の端が奥 (-Z) へ倒れる (パネル用。HUD は 0 のまま)。"""
        m = openvr.HmdMatrix34_t()
        a = -math.radians(float(tilt_deg or 0.0))
        m.m[0][0] = 1.0
        m.m[1][1] = m.m[2][2] = math.cos(a)
        m.m[1][2] = -math.sin(a)
        m.m[2][1] = math.sin(a)
        m.m[0][3], m.m[1][3], m.m[2][3] = center
        self.vroverlay.setOverlayWidthInMeters(handle, width)
        self._fn_transform(handle, openvr.TrackingUniverseSeated, openvr.byref(m))

    # ---------------------------------------------------------------- 'far' (本当に遠くに置く)
    def _far_dist(self):
        """'far' のオーバーレイを置く距離 (板から奥へ) [m]。HUD の奥行きより遠くはしない。"""
        d = self.depth.distance
        if self.mode == 'fakefar':
            d = min(d, max(0.05, float(HUD_FAKEFAR_DIST_M)))
        return d

    def _far_geom(self):
        """
        'far' のオーバーレイの中心 [m] と、板に対する拡大率 k を返す。
        基準の目 E0 から見て、板とぴったり重なる大きさ・位置に、板の _far_dist() 奥へ置く。
        """
        eo = self.depth.eye_offset
        e0 = (self.x + eo[0], self.y + eo[1], self.z + eo[2])
        ez0 = max(eo[2], HudDepth.NEAR_LIMIT)
        dist = self._far_dist()
        k = (ez0 + dist) / ez0
        pc = self.plate_center()
        return (e0[0] + (pc[0] - e0[0]) * k, e0[1] + (pc[1] - e0[1]) * k, self.z - dist), k

    def _far_map(self, eye, eye_dir=None):
        """
        'far' のオーバーレイが HUD の虚像 (板の HUD_DEPTH_DISTANCE_M 奥) より手前にあるとき、
        目 eye から虚像がオーバーレイの上のどこに見えるかを、絵の写し方 (左, 上, 右, 下) [px] で返す。
        オーバーレイが虚像と同じ距離なら (0, 0, W, H) のまま (描き直し不要 = 揺れない)。
        虚像は空間に固定 (前後に動いたときの大きさの補正はしない。20m 先ならほぼ変わらない)。
        eye_dir を渡すと 'hybrid': 見える方向は eye_dir (ゲームの画面の頭の位置) から、描く場所は eye (最新の頭の位置) から。
            O = E + (V - Eg) * t,  t = (E.z - オーバーレイの z) / (Eg.z - 虚像の z)
        """
        W, H = float(self.plate_w), float(self.plate_h)
        dist = self._far_dist()
        if dist >= self.depth.distance - 1e-9 and eye_dir is None:
            return (0.0, 0.0, W, H)
        eo = self.depth.eye_offset
        e0 = (self.x + eo[0], self.y + eo[1], self.z + eo[2])
        ez0 = max(eo[2], HudDepth.NEAR_LIMIT)
        fc, k = self._far_geom()
        big_d = ez0 + self.depth.distance                 # 基準の目 → 虚像
        z_virtual = e0[2] - big_d
        ex, ey, ez = eye
        gx, gy, gz = eye_dir if eye_dir is not None else eye
        if ez - fc[2] < HudDepth.NEAR_LIMIT or gz - z_virtual < HudDepth.NEAR_LIMIT:
            return None
        f = (ez - fc[2]) / (gz - z_virtual)                # 虚像 → オーバーレイ への縮め方
        s = f * big_d / (ez0 + dist)
        ox = ex - f * gx + f * e0[0] - s * e0[0]
        oy = ey - f * gy + f * e0[1] - s * e0[1]
        mppf = self.mpp * k
        dx = ((s - 1.0) * fc[0] + ox) / mppf
        dy = -((s - 1.0) * fc[1] + oy) / mppf
        w2, h2 = W / 2.0, H / 2.0
        return (w2 - s * w2 + dx, h2 - s * h2 + dy, w2 + s * w2 + dx, h2 + s * h2 + dy)

    def _far_wobble_ratio(self):
        """'far' の揺れの大きさ (頭の位置の予測がずれたとき、板の方式を 1.0 とした割合)。"""
        ez0 = max(self.depth.eye_offset[2], HudDepth.NEAR_LIMIT)
        v = ez0 + self.depth.distance
        lo = ez0 + self._far_dist()
        return ((1.0 - lo / v) / lo) / ((1.0 - ez0 / v) / ez0)

    def _setup_hud_overlay(self, h, order):
        """HUD (出力テクスチャ) を受け取るオーバーレイの共通設定。"""
        vo = self.vroverlay
        vo.setOverlayColor(h, 1.0, 1.0, 1.0)
        vo.setOverlayAlpha(h, 1.0)
        if self.stereo:
            # テクスチャの左半分を左目、右半分を右目に表示させる
            vo.setOverlayFlag(h, openvr.VROverlayFlags_SideBySide_Parallel, True)
            if HUD_STEREO_TEXEL_ASPECT:
                vo.setOverlayTexelAspect(h, float(HUD_STEREO_TEXEL_ASPECT))
        self._set_sort_order(h, order)

    def _show_for_mode(self):
        """今の見せ方で使うオーバーレイだけ表示する。"""
        vo = self.vroverlay
        show = [self._h_far, self._h_edge] if self.far else [self._h_frame]
        for h in (self._h_frame, self._h_edge, self._h_far):
            if h is None:
                continue
            if h in show and self._visible:
                vo.showOverlay(h)
            else:
                vo.hideOverlay(h)

    def _init_far(self):
        """遠いオーバーレイと、板の位置に出す縦線だけのオーバーレイを用意する (1回だけ)。"""
        if self._h_far is not None:
            return
        result, h = self.vroverlay.createOverlay(b'steam_vr_joystick_hud_far', b'HUD far')
        if result != 0:
            raise RuntimeError("createOverlay(far) failed with code {}".format(result))
        self._h_far = h
        self._setup_hud_overlay(h, int(HUD_OVERLAY_SORT_ORDER) + 1)
        self._place()
        # 板の位置: デバッグ用の縦線だけ (動かないので1回描けばよい)
        e = int(round(float(HUD_DEBUG_EDGE_PX)))
        if e <= 0:
            return
        cw, ch = self._clip_size()
        bw, bh = max(16, int(cw / self.mpp / self.ss)), max(16, int(ch / self.mpp / self.ss))      # 0.1.60: 覗く窓の大きさ
        img = Image.new('RGBA', (bw, bh), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        d.rectangle([0, 0, e - 1, bh - 1], fill=tuple(HUD_DEBUG_EDGE_COLOR))
        d.rectangle([bw - e, 0, bw - 1, bh - 1], fill=tuple(HUD_DEBUG_EDGE_COLOR))
        if HUD_DEBUG_EDGE_INNER_COLOR:
            e2 = max(1, e // 2)
            d.rectangle([e, 0, e + e2 - 1, bh - 1], fill=tuple(HUD_DEBUG_EDGE_INNER_COLOR))
            d.rectangle([bw - e - e2, 0, bw - e - 1, bh - 1], fill=tuple(HUD_DEBUG_EDGE_INNER_COLOR))
        gfx = self._gfx
        self._tex_edge = gfx.new_texture(bw, bh)
        gfx.upload(self._tex_edge, img, 0, 0, bh)
        gfx.finish()
        ts = openvr.Texture_t()
        ts.handle = int(self._tex_edge)
        ts.eType = gfx.texture_type
        ts.eColorSpace = openvr.ColorSpace_Auto
        self._edge_struct = ts
        self._edge_tex_wh = (bw, bh)             # 0.1.60: _edge_aspect が使う
        result, he = self.vroverlay.createOverlay(b'steam_vr_joystick_hud_edge', b'HUD edge')
        if result != 0:
            print("[HUD Warning] 縦線のオーバーレイを作れません (code {})".format(result))
            return
        self._h_edge = he
        self.vroverlay.setOverlayColor(he, 1.0, 1.0, 1.0)
        self.vroverlay.setOverlayAlpha(he, 1.0)
        self._set_sort_order(he, int(HUD_OVERLAY_SORT_ORDER))
        self._place()
        err = self._gfx.submit(self._fn_texture, he, ts)
        self._clear_gl_errors('縦線')
        if err != 0:
            print("[HUD Warning] 縦線のテクスチャを渡せません (error {})".format(err))

    def _far_clip(self, eye):
        """
        目 eye から板(窓)を通して見える範囲を、遠いオーバーレイの上の px の四角 (左, 上, 右, 下) で返す。
        目が板を越えていれば None。SACC のステンシル (ガラスの形で切り抜く) の代わり。
        """
        ex, ey, ez = eye
        pc = self.plate_center()
        if ez - pc[2] < HudDepth.NEAR_LIMIT:
            return None
        fc, k = self._far_geom()
        t = (ez - fc[2]) / (ez - pc[2])                     # 目 → 板 の線を、遠い面まで延ばす倍率
        hw, hh = self.plate_w * self.mpp / 2.0, self.plate_h * self.mpp / 2.0
        mppf = self.mpp * k
        cw, ch = self._clip_size()                         # 0.1.60: 覗く窓 (板の中心に置く。0.1.59 までは板と同じ)

        def far_px(px, py):
            fx = ex + (px - ex) * t
            fy = ey + (py - ey) * t
            return (fx - (fc[0] - hw * k)) / mppf, ((fc[1] + hh * k) - fy) / mppf
        x0, y0 = far_px(pc[0] - cw / 2.0, pc[1] + ch / 2.0)
        x1, y1 = far_px(pc[0] + cw / 2.0, pc[1] - ch / 2.0)
        return (x0, y0, x1, y1)

    def set_window_scale(self, ws, wws):
        """0.1.60: 覗く窓の大きさをその場で変える (プロファイル・GUI・コンフィグの 'hud.window_scale' / 'hud.window_width_scale')。
        変わるのは切り取りの四角とふちの線のオーバーレイの幅だけ。板のテクスチャの大きさは変えない (GL エラー 1281 を避ける)。"""
        lay = self.layout
        if not getattr(lay, 'table', False):
            return
        try:
            lay.set_clip(ws, wws)
            self._map_key = None                 # 写し方を計算し直す
            if self.initialized:
                self._place()                    # ふちの線のオーバーレイの幅 (_clip_size)
            print("[HUD] 覗く窓: {:.3f} x {:.3f} m (全体 {:.2f}、横 {:.2f})".format(
                lay.clip_w * self.mpp, lay.clip_h * self.mpp, float(ws), float(wws)))
        except Exception as e:
            print("[HUD Error] set_window_scale failed: {}".format(e))

    def _clip_size(self):
        """0.1.60: 覗く窓の大きさ (幅, 高さ) [m]。'table' では板より小さい。'auto' では板と同じ。"""
        lay = self.layout
        return (getattr(lay, 'clip_w', self.plate_w) * self.mpp, getattr(lay, 'clip_h', self.plate_h) * self.mpp)

    def set_position(self, x=None, y=None, z=None):
        """基準点(板の位置)を動かす。部品は全部いっしょに動く。"""
        if x is not None:
            self.x = float(x)
        if y is not None:
            self.y = float(y)
        if z is not None:
            self.z = float(z)
        if self._eye_fixed is not None:                             # 0.1.47: RECENTER で決めた目を空間に止めたまま
            e0 = self._eye_fixed
            self.depth.eye_offset = (e0[0] - self.x, e0[1] - self.y, e0[2] - self.z)
        elif self._eye_auto:
            self.depth.eye_offset = self._default_eye_offset()     # 基準の目はシート座標の原点のまま
        if self.initialized:
            try:
                self._place()
                self._map_key = None
            except Exception as e:
                print("[HUD Error] set_position failed: {}".format(e))

    # ---------------------------------------------------------------- HUD の中心の位置 (0.1.14)
    def _base_eye(self):
        """基準の目 E0 (シート座標)。HUD を動かしても E0 は動かさない (HUD_PLATE_POS + HUD_DEPTH_EYE_OFFSET か、シート座標の原点)。
        (0.1.47) RECENTER で決めた目 (_eye_fixed。users/vc_user.json に保存) があれば、それ。"""
        if self._eye_fixed is not None:
            return tuple(self._eye_fixed)
        if self._eye_auto:
            return (0.0, 0.0, 0.0)
        eo = HUD_DEPTH_EYE_OFFSET
        return tuple(float(HUD_PLATE_POS[i]) + float(eo[i]) for i in range(3))

    def _center_target(self, name):
        """HUD の中心を name ('low' / 'eye') にするときの基準点 (x, y)。"""
        adj = self._center_adj[name]
        if name == 'eye':
            # 窓の中心 (plate_center) が E0 の真正面に来る基準点 + 微調整
            e0 = self._base_eye()
            wc = getattr(self.layout, 'core_center', self.layout.window_center)     # 0.1.16: HUD の中心 (部品のまとまりの真ん中)
            return (e0[0] - wc[0] * self.mpp + adj[0], e0[1] + wc[1] * self.mpp + adj[1])
        return (float(HUD_PLATE_POS[0]) + adj[0], float(HUD_PLATE_POS[1]) + adj[1])

    def _move_keep_eye(self, x, y):
        """基準点を動かす。基準の目 E0 は空間に止めたまま (HUD_DEPTH_EYE_OFFSET を書いているときも)。"""
        e0 = self._base_eye()
        self.set_position(x=x, y=y)
        if not self._eye_auto:
            self.depth.eye_offset = (e0[0] - self.x, e0[1] - self.y, e0[2] - self.z)
            self._map_key = None
            if self.initialized:
                try:
                    self._place()
                except Exception as e:
                    print("[HUD Error] _place failed: {}".format(e))

    def set_center(self, name, quiet=False):
        """HUD の中心を 'low' (HUD_PLATE_POS) / 'eye' (窓の中心を基準の目の真正面) にする (Y キー)。"""
        self.center = 'eye' if name == 'eye' else 'low'
        x, y = self._center_target(self.center)
        self._move_keep_eye(x, y)
        if not quiet:
            print("[HUD] HUD の中心: {}".format(
                "目の真正面 (SACC と同じ。VR 向け)" if self.center == 'eye' else "低い位置 (HUD_PLATE_POS。フラットのゲーム向け)"))
            self.save_position()            # 0.1.47

    def nudge_center(self, dy):
        """今の中心の位置を上下に dy [m] 動かす (, / . キー。このセッションだけ)。固定する値をコンソールに出す。"""
        adj = self._center_adj[self.center]
        adj[1] += dy
        x, y = self._center_target(self.center)
        self._move_keep_eye(x, y)
        print("[HUD] HUD を{} {:.3f}m: HUD_CENTER_{}_ADJUST_M = ({:.3f}, {:.3f}) (users/ に保存。0.1.56 からプロファイルごと)".format(
            "上へ" if dy > 0 else "下へ", abs(dy), 'EYE' if self.center == 'eye' else 'LOW', adj[0], adj[1]))
        self.save_position()

    # ---------------------------------------------------------------- (0.1.47) HUD の位置の保存
    # HUD の上下 (, / . キー、コンフィグの POSITION ▸ HUD UP / DOWN)、中心 (Y、HUD CENTER)、基準の目 (H、RECENTER) を
    # users/vc_user.json の 'hud.position' に保存し、次の起動で戻す (0.1.46 までは、このセッションだけだった。ユーザーの依頼 2026-11-26)。
    #   {"center": "low" / "eye", "adjust": {"low": [右, 上], "eye": [右, 上]}, "eye": [x, y, z] (シート座標の E0) か null}
    def position_state(self):
        return {'center': self.center,
                'adjust': {'low': [round(v, 4) for v in self._center_adj['low']], 'eye': [round(v, 4) for v in self._center_adj['eye']]},
                'eye': [round(v, 4) for v in self._eye_fixed] if self._eye_fixed is not None else None}

    def save_position(self):
        try:
            save_user_setting('hud.position', self.position_state(), self.position_profile)   # 0.1.56: プロファイルごと
        except Exception as e:
            print("[HUD] Warning: HUD の位置を保存できません: {}".format(e))

    def apply_position(self, st, src='users/vc_user.json'):
        """保存した 'hud.position' を効かせる (起動のあとと、0.1.56 からはプロファイルを切り替えたとき)。おかしい値は使わない。"""
        try:
            adj = st.get('adjust') or {}
            for k in ('low', 'eye'):
                if isinstance(adj.get(k), list) and len(adj[k]) == 2:
                    self._center_adj[k] = [float(adj[k][0]), float(adj[k][1])]
            eye = st.get('eye')
            if isinstance(eye, list) and len(eye) == 3 and HUD_RECENTER_ENABLED:
                self._eye_fixed = tuple(float(v) for v in eye)
            elif not HUD_RECENTER_ENABLED and self._eye_fixed is not None:   # 0.1.61: RECENTER を使わないときは、保存した目も使わない
                self._eye_fixed = None
                self.depth.eye_offset = self._default_eye_offset()
            self.set_center(st.get('center', self.center), quiet=True)
            if self.far:
                self._place()
            print("[HUD] {} の HUD の位置を使います (中心 {}、上下 {:+.3f}m)".format(
                src, self.center, self._center_adj[self.center][1]))
        except Exception as e:
            print("[HUD] Warning: 保存した HUD の位置を使えません: {}".format(e))
        self.log_base_eye('起動時')

    def log_base_eye(self, when):
        """(0.1.47) 基準の目 E0 のシート座標を 1 行出す (目の位置を決める参考のログ。ユーザーの決定 2026-11-25)。"""
        try:
            e0 = self._base_eye()
            src = 'RECENTER で保存' if self._eye_fixed is not None else ('シート座標の原点' if self._eye_auto else 'HUD_DEPTH_EYE_OFFSET')
            print("[HUD] {}の基準の目 E0 (シート座標) = ({:.3f}, {:.3f}, {:.3f}) ({})".format(when, e0[0], e0[1], e0[2], src))
        except Exception as e:
            print("[HUD] Warning: 基準の目の位置を出せません: {}".format(e))

    def default_position(self):
        """(0.1.56) 位置を [CONFIG] の値にする (保存は消さない。保存の無いプロファイルに切り替えたとき)。"""
        self._center_adj = {'low': [float(v) for v in HUD_CENTER_LOW_ADJUST_M][:2],
                            'eye': [float(v) for v in HUD_CENTER_EYE_ADJUST_M][:2]}
        self._eye_fixed = None
        self.depth.eye_offset = self._default_eye_offset()
        self.set_center('eye' if str(HUD_CENTER) == 'eye' else 'low', quiet=True)
        self._map_key = None
        if self.far:
            self._place()

    def reset_position(self):
        """保存した位置を消して、[CONFIG] の値に戻す (コンフィグの POSITION ▸ POS RESET)。
        (0.1.56) 消すのは今のプロファイルの保存。全体の users/vc_user.json に位置があれば、そちらに戻す。"""
        self.default_position()
        try:
            save_user_setting('hud.position', None, self.position_profile, remove=True)
        except Exception:
            pass
        g = load_user_settings(None).get('hud.position') if self.position_profile else None
        if isinstance(g, dict):
            print("[HUD] このプロファイルの HUD の位置の保存を消しました")
            self.apply_position(g, '全体の users/vc_user.json')
            return
        print("[HUD] HUD の位置を既定に戻しました (保存も消しました)")

    # ---------------------------------------------------------------- 奥行きの操作
    def recenter_depth(self):
        """
        今の頭の位置を基準の目の位置にする (このセッションだけ)。
        ずっと使うなら、表示された値を [CONFIG] HUD_DEPTH_EYE_OFFSET に書く。
        """
        off = self.depth.offset_from((self.x, self.y, self.z))
        if off is None:
            print("[HUD] 頭の位置がまだ取れていません")
            return
        self.depth.eye_offset = off
        self._eye_fixed = (self.x + off[0], self.y + off[1], self.z + off[2])   # 0.1.47: HUD を上下しても目は止めたまま。保存する
        self._map_key = None
        if self.far:
            self._place()          # 遠いオーバーレイを新しい基準の目に合わせて置き直す
        print("[HUD] 基準の目の位置を変更: HUD_DEPTH_EYE_OFFSET = ({:.3f}, {:.3f}, {:.3f})  (users/vc_user.json に保存)".format(*off))
        print("[HUD] 基準の目 E0 (シート座標) = ({:.3f}, {:.3f}, {:.3f})".format(*self._eye_fixed))   # 0.1.47: 起動時の行と比べる用
        self.save_position()

    def set_depth_distance(self, meters):
        """HUD の奥行き [m] を実行中に変える。"""
        self.depth.set_distance(meters)
        self._map_key = None

    # ---------------------------------------------------------------- 素材テクスチャ (PIL → tex_src)
    def _prep(self, img):
        """素材の画像を渡す前の下ごしらえ (バックエンドによらない部分だけ。上下の並べ替えはバックエンド)。"""
        if self.PREMULTIPLY_ALPHA:
            from PIL import ImageChops
            r, g, b, a = img.split()
            img = Image.merge('RGBA', (ImageChops.multiply(r, a), ImageChops.multiply(g, a),
                                       ImageChops.multiply(b, a), a))
        return img

    def _upload_region(self, img, px, py):
        """素材テクスチャの (px, py) [左上, 上から数える] に img を書き込む。"""
        self._gfx.make_current()
        self._gfx.upload(self._tex, self._prep(img), px, py, self.plate_h)

    # ---------------------------------------------------------------- 出力テクスチャ (FBO)
    def _map_rect(self, mp):
        """写し方 (s, ox, oy)[m] を、板の px 座標での「素材を描く四角」(x0, y0, x1, y1) にする。"""
        s, ox, oy = mp
        cx, cy, _ = self.plate_center()
        w2, h2 = self.plate_w / 2.0, self.plate_h / 2.0
        dx = ((s - 1.0) * cx + ox) / self.mpp
        dy = -((s - 1.0) * cy + oy) / self.mpp
        return (w2 - s * w2 + dx, h2 - s * h2 + dy, w2 + s * w2 + dx, h2 + s * h2 + dy)

    def _n_eyes(self):
        return 2 if self.stereo else 1

    def _draw_output(self, maps):
        """
        素材テクスチャを、目ごとの写し方 maps[i] で出力テクスチャへ描く (+ デバッグ用の縦線)。
        立体視なら出力テクスチャの左半分 = 左目、右半分 = 右目。GPU は self._gfx (HudGfx) だけで使う。
        """
        gfx = self._gfx
        W, H = self.plate_w, self.plate_h
        gfx.make_current()
        if len(getattr(self, '_outs', ())) > 1:
            # ダブルバッファ: 今 SteamVR に渡しているのとは別の1枚に描く
            self._out_i = 1 - self._out_i
            self._fbo = self._outs[self._out_i]
            self._tex_out = gfx.output_texture(self._fbo)
            self._tex_struct.handle = int(self._tex_out)
        if self._src_dirty and int(HUD_MIPMAP_MAX_LEVEL) > 0:
            gfx.gen_mipmap(self._tex)          # 中身が変わったときだけ縮小用の絵を作り直す
            self._src_dirty = False
        gfx.begin_output(self._fbo, W, H, self.out_w, self.out_h, self._n_eyes())
        e = float(HUD_DEBUG_EDGE_PX) * self.ss
        for i, mp in enumerate(maps):
            gfx.set_eye(i)
            if mp is not None and mp[0] == 'far':
                # 'far': 写し方 (qx0..qy1) で描き、板(窓)から見える範囲 (x0..y1, 出力の px) の外は描かない
                _, x0, y0, x1, y1, qx0, qy0, qx1, qy1 = mp
                if x1 > x0 and y1 > y0:
                    gfx.draw_textured(self._tex, qx0, qy0, qx1, qy1, clip=(x0, y0, x1, y1))
                    if not HUD_LOG_CLIP:
                        self._draw_log_unclipped(qx0, qy0, qx1, qy1)
                    if HUD_DEBUG_CROSSHAIR:
                        self._draw_crosshair(qx0, qy0, qx1, qy1)
                continue
            if mp is not None:
                x0, y0, x1, y1 = self._map_rect(mp)
                gfx.draw_textured(self._tex, x0, y0, x1, y1)
            if e > 0 and not self.far:
                # 外側: 太い暗い線 / そのすぐ内側: 半分の太さの明るめの線 (明るい背景でも暗い背景でも見える)
                # 0.1.60: 線は覗く窓のふち (板の中心から ±窓の幅/2。'auto' では板のふち)
                cwp = float(getattr(self.layout, 'clip_w', W))
                chp = min(float(H), float(getattr(self.layout, 'clip_h', H)))
                el = (float(W) - cwp) / 2.0              # 左の線の外側の x
                er = el + cwp                            # 右の線の外側の x
                et, eb = (float(H) - chp) / 2.0, (float(H) + chp) / 2.0   # 0.1.60: 線の高さも覗く窓の高さ ('auto' では板の高さ)
                gfx.fill_rect(HUD_DEBUG_EDGE_COLOR, el, et, el + e, eb)
                gfx.fill_rect(HUD_DEBUG_EDGE_COLOR, er - e, et, er, eb)
                if HUD_DEBUG_EDGE_INNER_COLOR:
                    e2 = e / 2.0
                    gfx.fill_rect(HUD_DEBUG_EDGE_INNER_COLOR, el + e, et, el + e + e2, eb)
                    gfx.fill_rect(HUD_DEBUG_EDGE_INNER_COLOR, er - e - e2, et, er - e, eb)
        gfx.end_output(self._fbo)

    def _draw_log_unclipped(self, qx0, qy0, qx1, qy1):
        """
        0.1.14 (HUD_LOG_CLIP = False): ログの場所だけ、窓の切り抜きなしでもう一度描く (写し方は HUD と同じ = 遠くに見える)。
        draw_textured は混ぜずに上書きなので、窓の中で重なった所は同じ色のまま。
        """
        logs = getattr(self.layout, 'logs', None)
        if not logs:
            return
        try:
            W, H = float(self.plate_w), float(self.plate_h)
            sx, sy = (qx1 - qx0) / W, (qy1 - qy0) / H
            ox, oy = self.out_w / W, self.out_h / H             # 板の px → 出力の px
            u0 = min(lg.base[0] for lg in logs)
            v0 = min(lg.base[1] for lg in logs)
            u1 = max(lg.base[0] + lg.size[0] for lg in logs)
            v1 = max(lg.base[1] + lg.size[1] for lg in logs)
            r = (int(_hud_clamp((qx0 + u0 * sx) * ox, 0, self.out_w)), int(_hud_clamp((qy0 + v0 * sy) * oy, 0, self.out_h)),
                 int(round(_hud_clamp((qx0 + u1 * sx) * ox, 0, self.out_w))),
                 int(round(_hud_clamp((qy0 + v1 * sy) * oy, 0, self.out_h))))
            if r[2] > r[0] and r[3] > r[1]:
                self._gfx.draw_textured(self._tex, qx0, qy0, qx1, qy1, clip=r)
        except Exception:
            pass

    def _draw_crosshair(self, qx0, qy0, qx1, qy1):
        """
        0.1.13 検証用: 基準の目 E0 の真正面 (HUD の絵の上の点) に十字線を描く。絵と同じ写し方 (qx0..qy1) で置くので、
        HUD の記号と同じ 20m 先に見える。頭を動かしてもここが景色に対して止まって見えれば、位置合わせが合っている。
        """
        try:
            eo = self.depth.eye_offset
            wl, wt = self.layout.window[0], self.layout.window[1]
            if HUD_DEBUG_CROSSHAIR_AT == 'plate':
                u, v = -wl, -wt                             # HUD の基準点
            elif HUD_DEBUG_CROSSHAIR_AT == 'window':
                u, v = self.plate_w / 2.0, self.plate_h / 2.0     # 0.1.18: 窓 (板) の真ん中
            elif HUD_DEBUG_CROSSHAIR_AT == 'center':
                cc = getattr(self.layout, 'core_center', None)      # 0.1.16: HUD の中心 (部品のまとまりの真ん中)
                u, v = (cc[0] - wl, cc[1] - wt) if cc else (self.plate_w / 2.0, self.plate_h / 2.0)
            else:
                u = eo[0] / self.mpp - wl                   # 基準の目の真正面。素材テクスチャの px (左上から)
                v = -eo[1] / self.mpp - wt
            W, H = float(self.plate_w), float(self.plate_h)
            sx, sy = (qx1 - qx0) / W, (qy1 - qy0) / H
            cx, cy = qx0 + u * sx, qy0 + v * sy
            a = float(HUD_DEBUG_CROSSHAIR_PX) * self.ss * sx
            w = max(1.0, float(HUD_DEBUG_CROSSHAIR_WIDTH_PX) * self.ss * sx) / 2.0
            col = HUD_DEBUG_CROSSHAIR_COLOR if HUD_DEBUG_CROSSHAIR_COLOR is not None else HUD_TEXT_COLOR
            self._gfx.fill_rect(col, cx - a, cy - w, cx + a, cy + w)
            self._gfx.fill_rect(col, cx - w, cy - a, cx + w, cy + a)
        except Exception:
            pass

    def _eye_maps(self, eyes_now=None, eyes_dir=None):
        """
        目ごとの写し方のタプル (丸めない = Python の倍精度のまま)。板を越えた目は前回の値のまま。
        eyes_now / eyes_dir を渡すと 'hybrid' ('fakefar' / 'far' のみ): 描く場所は eyes_now、見える方向は eyes_dir から。
        """
        n = self._n_eyes()
        ident = (1.0, 0.0, 0.0)
        if self.far:
            ident = ('far', 0, 0, self.out_w, self.out_h, 0.0, 0.0, float(self.plate_w), float(self.plate_h))  # 切り抜かない
            if self.mode == 'far' and not HUD_FAR_WINDOW_CLIP:
                return (ident,) * n          # 'far' は頭の位置を使わない (位置合わせは SteamVR、切り抜きもしない)
        if not self.depth.is_active():
            return (ident,) * n
        if eyes_now is not None:
            eyes = list(eyes_now)
            dirs = list(eyes_dir) if eyes_dir is not None else list(eyes_now)
        else:
            self.depth.update()
            eyes = self.depth.eye_positions(self.stereo)
            dirs = eyes
        if eyes is None:
            return (ident,) * n
        if self.stereo and HUD_STEREO_SWAP:
            eyes = eyes[::-1]
            dirs = dirs[::-1]
        prev = self._map_key if self._map_key is not None else (ident,) * n
        out = []
        if self.far:
            # 出力テクスチャの px に丸める (変わったときだけ描き直す)
            sx = self.out_w / float(self.plate_w)
            sy = self.out_h / float(self.plate_h)
            for i, eye in enumerate(eyes):
                c = self._far_clip(eye)
                q = self._far_map(eye, dirs[i] if eyes_now is not None else None)
                if c is None or q is None:
                    # 目が板を越えた (板を裏から見ている): SACC と同じく見えなくする。
                    # HUD_DEPTH_CLAMP_NEAR = True のときだけ、前の絵のまま止める
                    if HUD_DEPTH_CLAMP_NEAR and prev[i] and prev[i][0] == 'far':
                        out.append(prev[i])
                    else:
                        out.append(('far', 0, 0, 0, 0) + ident[5:])     # 切り抜きの幅 0 = 何も描かない
                    continue
                r = ('far',
                     int(round(_hud_clamp(c[0] * sx, 0, self.out_w))), int(round(_hud_clamp(c[1] * sy, 0, self.out_h))),
                     int(round(_hud_clamp(c[2] * sx, 0, self.out_w))), int(round(_hud_clamp(c[3] * sy, 0, self.out_h))),
                     float(q[0]), float(q[1]), float(q[2]), float(q[3]))
                out.append(r)
            return tuple(out)
        for i, eye in enumerate(eyes):
            mp = self.depth.mapping((self.x, self.y, self.z), eye)
            out.append(prev[i] if mp is None else (float(mp[0]), float(mp[1]), float(mp[2])))
        return tuple(out)

    # ---------------------------------------------------------------- ゲームの画面と同じ vsync に出す (HUD_GAME_SYNC)
    def _sync_active(self):
        return (self._thread is not None and bool(HUD_GAME_SYNC) and _HUD_POSE.source == 'game'
                and (str(HUD_POSE_SOURCE) == 'game' or (str(HUD_POSE_SOURCE) == 'hybrid' and not self.far)))

    def _sync_new_frame(self, key):
        """
        新しいゲームのフレームに気づいたら、「その頭の位置の写し方 key を、いつ SteamVR に渡すか」を予約する。
        眠って待つと、その間にゲームのフレームを見落とす (見落とすと FPS を低く見積もり、待ちがさらに伸びる悪循環になる)。
        なので予約だけして、描画スレッドは 2ms ごとの確認を続け、時刻が来たら描いて渡す (_sync_release)。
        """
        fr = _HUD_POSE.frames
        if fr == self._sync_frame:
            return
        self._sync_frame = fr
        t_det = _HUD_POSE.last_change
        if self._last_detect is not None:
            dt = t_det - self._last_detect
            if 0.003 < dt < 0.5:
                self._game_dt = dt if self._game_dt is None else self._game_dt * 0.8 + dt * 0.2
        self._last_detect = t_det
        hold, k = self._sync_hold(t_det)
        self._pend.append((hold, key, t_det, k))
        while len(self._pend) > 8:                                  # 念のため (たまりすぎたら古いものから捨てる)
            self._pend.popleft()

    def _sync_hold(self, t_det):
        """ゲームのフレーム (頭の位置を t_det に見つけた) が画面に出る直前の vsync の時刻と、そこまでの vsync の数。"""
        hold, k = 0.0, 0
        try:
            frame, _ = _hud_display_timing()
            r = _hud_vrsystem().getTimeSinceLastVsync()
            if not (isinstance(r, tuple) and r[0]):
                raise RuntimeError('no vsync')
            now = time.time()
            last_v = now - (float(r[1]) % frame)                    # 直前の vsync の時刻
            t0 = t_det - 0.5 * float(HUD_GAME_POSE_POLL_SEC)       # ゲームが頭の位置を受け取ったおおよその時刻

            def vsync_after(tm):
                return last_v + math.ceil((tm - last_v) / frame - 1e-6) * frame
            v1 = vsync_after(t0)                                    # 頭の位置を受け取った後の最初の vsync
            if HUD_GAME_SYNC_DELAY_VSYNC is not None:
                k = max(0, int(HUD_GAME_SYNC_DELAY_VSYNC))
            else:
                gdt = self._game_dt if self._game_dt else frame
                v_show = vsync_after(t0 + gdt - float(HUD_GAME_SYNC_RENDER_MARGIN_SEC))  # ゲームのフレームが出る vsync (見積もり)
                k = max(0, int(round((v_show - v1) / frame)))      # その直前の vsync = v1 から k 個目
            if k > 0:
                hold = v1 + (k - 1) * frame + float(HUD_GAME_SYNC_AFTER_VSYNC_SEC)
        except Exception:
            hold, k = 0.0, 0
        return hold, k

    def _sync_release(self):
        """予約の時刻が来たものを取り出す (いちばん新しいもの)。なければ None。"""
        now = time.time() + 0.0005
        due = None
        while self._pend and self._pend[0][0] <= now:
            due = self._pend.popleft()
        return due

    # ---------------------------------------------------------------- 'hybrid' (2つの頭の位置を組み合わせる)
    def _hybrid_on(self):
        """'hybrid' か 'display' で、vsync ごとに描く方式が使えるとき。"""
        return (self._thread is not None and str(HUD_POSE_SOURCE) in ('hybrid', 'display') and self.far
                and self.depth.is_active() and self._fbo is not None)

    def _display_predict_sec(self):
        """
        'display' で描き続けるときの先読み: 常に「今から一定時間先」(vsync に合わせない = 時間とともに途切れず動く)。
        それ以外は None (= vsync に合わせた自動の先読み)。
        """
        if not (self._display_on() and HUD_DISPLAY_CONTINUOUS):
            return None
        if HUD_DISPLAY_PREDICT_SEC is not None:
            base = float(HUD_DISPLAY_PREDICT_SEC)
        else:
            try:
                frame, photons = _hud_display_timing()
            except Exception:
                frame, photons = 1.0 / 90.0, 0.011
            base = 0.5 * frame + photons          # 描いてから光るまでの平均 (次に読まれるまで平均半フレーム + 光るまで)
            if HUD_DISPLAY_LATENCY_COMP and self._lat_ema and not self._late_shift_on():
                base += self._lat_ema              # 頭の位置を読んでから渡し終わるまでの実際の時間 (GPU 待ちなど)
        return max(0.0, min(0.1, base + float(HUD_DEPTH_PREDICT_EXTRA_SEC)))

    def _display_on(self):
        return str(HUD_POSE_SOURCE) == 'display'

    def _hybrid_poll(self):
        """ゲームの頭の位置を確かめ、新しいフレームなら「いつ画面に出るか」と一緒に予約する (描かない)。"""
        try:
            g = _HUD_POSE.read(None)
        except Exception:
            return
        if _HUD_POSE.source != 'game' or g is None:
            self._pend.clear()
            self._shown_dir = None                   # ゲームの姿勢がないときは、最新の頭の位置だけで描く
            return
        fr = _HUD_POSE.frames
        if fr == self._sync_frame:
            return
        self._sync_frame = fr
        t_det = _HUD_POSE.last_change
        if self._last_detect is not None:
            dt = t_det - self._last_detect
            if 0.003 < dt < 0.5:
                self._game_dt = dt if self._game_dt is None else self._game_dt * 0.8 + dt * 0.2
        self._last_detect = t_det
        hold, k = self._sync_hold(t_det) if HUD_GAME_SYNC else (0.0, 0)
        eyes_g = self.depth.eyes_from(g[0], g[1], self.stereo)
        self._pend.append((hold, eyes_g, t_det, k))
        while len(self._pend) > 8:
            self._pend.popleft()

    def _hybrid_next_tick(self):
        """
        次に描く時刻。'hybrid' = 次の vsync の HUD_RENDER_AFTER_VSYNC_SEC 後。
        'display' = 次の vsync の HUD_DISPLAY_RENDER_LEAD_SEC 前 (SteamVR が姿勢を読む直前。過ぎていたらその次)。
        """
        try:
            frame, _ = _hud_display_timing()
            r = _hud_vrsystem().getTimeSinceLastVsync()
            if isinstance(r, tuple) and r[0]:
                now = time.time()
                to_v = frame - float(r[1]) % frame
                if self._display_on():
                    tick = now + to_v - float(HUD_DISPLAY_RENDER_LEAD_SEC)
                    if tick < now + 0.0005:
                        tick += frame
                    return tick
                return now + to_v + float(HUD_RENDER_AFTER_VSYNC_SEC)
        except Exception:
            pass
        return time.time() + 1.0 / max(10.0, float(HUD_MAX_FPS))

    def _hybrid_maps(self):
        """
        'hybrid' の写し方: 最新の頭の位置 (予測) と、今画面に出ているゲームのフレームの頭の位置から。
        'display' の写し方: 最新の頭の位置 (予測) だけから ('far' と同じ見え方)。
        """
        if self._display_on():
            self._pend.clear()
            self._shown_dir = None
        due = self._sync_release()
        if due is not None:
            self._shown_dir = due[1]
            self._stats_record(due[2], due[3])
        if self._fixed_ref_on():
            # 0.1.13: 絵は基準の目 E0 から見た形 (毎回同じ写し方)。頭の動きは _late_shift_apply がすべて直す
            eyes_ref = self._fixed_ref_eyes()
            self._t_pose = time.time()
            self._shift_ref_next = self._mid(eyes_ref)
            return self._eye_maps(eyes_ref, eyes_ref)
        lf = self._pose_full_fresh()
        if lf is not None:
            # 0.1.11 'full': 別スレッドが計算した写し方を代入するだけ (OpenGL 側は計算しない)
            self._t_pose = lf[0]
            self._shift_ref_next = lf[2]
            return lf[1]
        try:
            lp = self._pose_from_thread()
            if lp is not None:
                p = lp[1]                                   # 0.1.9: 別スレッドの計算結果を代入するだけ
                self._t_pose = lp[0]
            else:
                p = _read_head_pose(self._display_predict_sec())
                self._t_pose = time.time()
        except Exception:
            p = None
        if p is None:
            return self._map_key if self._map_key is not None else self._eye_maps()
        self.depth.head = tuple(float(v) for v in p[0])
        self.depth.rot = p[1]
        self.depth._refresh_eyes()
        eyes_now = self.depth.eyes_from(self.depth.head, self.depth.rot, self.stereo)
        self._shift_ref_next = self._mid(eyes_now)     # この絵を作った目 (両目の真ん中)。渡したら _shift_ref になる
        return self._eye_maps(eyes_now, self._shown_dir or eyes_now)

    def _draw_mode_text(self):
        """今の描き方 (起動時・切り替え時にコンソールへ出す)。"""
        src = str(HUD_POSE_SOURCE)
        if self._hybrid_on():
            if src == 'display' and HUD_DISPLAY_CONTINUOUS:
                return "display (vsync を待たず {:.1f}ms ごとに、常に {:.1f}ms 先を予測して描いて渡し続ける{})".format(
                    1000.0 * float(HUD_DISPLAY_INTERVAL_SEC), 1000.0 * (self._display_predict_sec() or 0.0),
                    "、出力テクスチャ2枚を交互" if len(getattr(self, '_outs', ())) > 1 else "")
            if src == 'display':
                return "display (vsync ごとに、次の vsync の {:.1f}ms 前に最新の予測で描く)".format(
                    1000.0 * float(HUD_DISPLAY_RENDER_LEAD_SEC))
            return "hybrid (vsync ごとに描く。見える方向はゲームの画面の頭の位置から)"
        if src in ('game', 'hybrid'):
            return "game (ゲームのフレームごとに描く)"
        if src == 'display' and not self.far:
            return "predict ('plate' では display は使えないため、vsync ごとに予測で描く)"
        return "predict (vsync ごとに予測で描く)"

    def _sync_next_time(self):
        """次の予約の時刻 (描画スレッドがそこまでに起きるため)。"""
        return self._pend[0][0] if self._pend else None

    # ---------------------------------------------------------------- 統計 (描き直しが間に合っているか)
    def toggle_stats(self):
        """統計の表示を入/切 (コンソールの S キー)。"""
        self._stats_sec = 0.0 if self._stats_sec > 0 else 5.0
        self._stats_reset(time.time())
        print("[HUD] 統計の表示: {}".format("{:.0f} 秒ごと".format(self._stats_sec) if self._stats_sec > 0 else "切"))

    def _stats_reset(self, now):
        if getattr(self, '_comp_watch', None) is not None:
            self._comp_watch.reset()
        self._st = {'t0': now, 'submits': 0, 'frames0': _HUD_POSE.frames, 'drawn': 0, 'skipped': 0,
                    'lat_sum': 0.0, 'lat_max': 0.0, 'late': 0, 'last_frame': _HUD_POSE.frames,
                    'wait_sum': 0.0, 'k_sum': 0}

    def _stats_record(self, t_det, k):
        """同期のとき: 予約したゲームのフレームを渡したときに記録する。"""
        if self._stats_sec <= 0:
            return
        st = self._st
        if not self._hybrid_on():
            st['submits'] += 1
        st['drawn'] += 1
        now = time.time()
        lat = now - t_det
        st['lat_sum'] += lat
        st['lat_max'] = max(st['lat_max'], lat)
        st['k_sum'] += k
        st['wait_sum'] += lat
        fr = _HUD_POSE.frames
        self._stats_vsync_check(st)

    def _stats_vsync_check(self, st):
        try:
            frame, _ = _hud_display_timing()
            r = _hud_vrsystem().getTimeSinceLastVsync()
            if isinstance(r, tuple) and r[0]:
                rem = frame - (float(r[1]) % frame)              # 渡し終えたとき、次の vsync までの残り
                if rem < float(HUD_STATS_LATE_MARGIN_SEC):
                    st['late'] += 1
                st['rem_n'] = st.get('rem_n', 0) + 1
                st['rem_sum'] = st.get('rem_sum', 0.0) + rem
                st['rem_min'] = min(st.get('rem_min', 1.0), rem)
        except Exception:
            pass

    def _stats_on_submit(self, waited=0.0):
        """
        HUD を渡すたびに記録する。'game' のとき、新しいゲームのフレームについて
          ・気づいてから SteamVR に渡し終わるまでの時間
          ・渡した時点で、次の vsync まで HUD_STATS_LATE_MARGIN_SEC 未満だったか (SteamVR の合成に間に合わない恐れ)
          ・前に描いたフレームから、描かずに飛ばしたゲームのフレームがあるか
        """
        if self._stats_sec <= 0:
            return
        st = self._st
        st['submits'] += 1
        if _HUD_POSE.source != 'game':
            return
        fr = _HUD_POSE.frames
        if fr == st['last_frame']:
            return
        st['skipped'] += max(0, fr - st['last_frame'] - 1)
        st['last_frame'] = fr
        st['drawn'] += 1
        lat = time.time() - _HUD_POSE.last_change
        st['lat_sum'] += lat
        st['lat_max'] = max(st['lat_max'], lat)
        try:
            frame, _ = _hud_display_timing()
            r = _hud_vrsystem().getTimeSinceLastVsync()
            if isinstance(r, tuple) and r[0]:
                if frame - (float(r[1]) % frame) < float(HUD_STATS_LATE_MARGIN_SEC):
                    st['late'] += 1
        except Exception:
            pass

    def _stats_maybe_print(self):
        if self._stats_sec <= 0:
            return
        now = time.time()
        st = self._st
        dt = now - st['t0']
        if dt < self._stats_sec:
            return
        games = _HUD_POSE.frames - st['frames0']
        n = max(1, st['drawn'])
        if self._sync_active() or self._hybrid_on():
            st['skipped'] = max(0, games - st['drawn'])     # 予約したのに渡さずに次へ進んだフレーム
        if self._hybrid_on() and self._display_on() and HUD_DISPLAY_CONTINUOUS:
            dn = max(1, st.get('dl_n', 0))
            print("[HUD 統計] display (描き続ける) | HUD を渡した {:.1f}回/s ({:.1f}ms ごと) | 頭の位置を読んでから渡し終わるまで "
                  "平均 {:.1f}ms 最大 {:.1f}ms うち GPU 待ち 平均 {:.1f}ms | 先読み {:.1f}ms".format(
                      st['submits'] / dt, 1000.0 * dt / max(1, st['submits']),
                      1000.0 * st.get('dl_sum', 0.0) / dn, 1000.0 * st.get('dl_max', 0.0),
                      1000.0 * st.get('fin_sum', 0.0) / dn, 1000.0 * (self._display_predict_sec() or 0.0))
                  + (" | ずらし {:.0f}回/s 最大 {:.1f}mm 止まった最長 {:.1f}ms (切り替え: コピー + {} vsync 後, 待ち 平均 {:.1f}ms, 10ms 超 {} 回)".format(
                      st.get('sh_n', 0) / dt, 1000.0 * st.get('sh_max', 0.0), 1000.0 * st.get('sh_gap', 0.0),
                      int(HUD_LATE_SHIFT_SWITCH_VSYNC), 1000.0 * st.get('cw_sum', 0.0) / max(1, st.get('cw_n', 0)),
                      st.get('sh_gap10', 0))
                     if self._late_shift_on() else " | ずらし 切")
                  + (self._comp_watch.text(dt) if self._comp_watch is not None else ""))
            self._stats_reset(now)
            return
        if self._hybrid_on() and self._display_on():
            rn = max(1, st.get('rem_n', 0))
            print("[HUD 統計] display | HUD を渡した {:.1f}回/s (vsync ごとが目標) | 渡し終えたとき次の vsync まで "
                  "平均 {:.1f}ms 最小 {:.1f}ms (0 に近いほど間に合っていない恐れ)".format(
                      st['submits'] / dt, 1000.0 * st.get('rem_sum', 0.0) / rn, 1000.0 * st.get('rem_min', 0.0)))
            self._stats_reset(now)
            return
        if _HUD_POSE.source == 'game':
            if self._hybrid_on():
                print("[HUD 統計] hybrid | ゲーム {:.1f}fps | HUD を渡した {:.1f}回/s (vsync ごと) | ゲームのフレームが画面に出るまで "
                      "平均 {:.1f}ms | 待った vsync 平均 {:.2f} | 予約を使わず飛ばしたフレーム {}回 | ゲームの1フレーム {:.1f}ms".format(
                          games / dt, st['submits'] / dt, 1000.0 * st['lat_sum'] / n, float(st['k_sum']) / n,
                          st['skipped'], 1000.0 * (self._game_dt or 0.0)))
                self._stats_reset(now)
                return
            print("[HUD 統計] ゲーム {:.1f}fps | HUD を渡した {:.1f}回/s | ゲームのフレームに気づいてから渡し終わるまで "
                  "平均 {:.1f}ms 最大 {:.1f}ms | vsync 直前 (<{:.0f}ms) {}回 ({:.0f}%) | 描かずに飛ばしたフレーム {}回 | "
                  "同期: 待った vsync 平均 {:.2f} ゲームの1フレーム {:.1f}ms".format(
                      games / dt, st['submits'] / dt, 1000.0 * st['lat_sum'] / n, 1000.0 * st['lat_max'],
                      1000.0 * float(HUD_STATS_LATE_MARGIN_SEC), st['late'], 100.0 * st['late'] / n, st['skipped'],
                      float(st['k_sum']) / n, 1000.0 * (self._game_dt or 0.0)))
        else:
            print("[HUD 統計] 頭の位置は predict | HUD を渡した {:.1f}回/s".format(st['submits'] / dt))
        self._stats_reset(now)

    def _submit(self):
        t0 = time.time()
        self._gpu_wait()                           # GPU が描き終わるまで待つ (ゲームが GPU を使い切っていると長くなる)
        self._t_finish = time.time() - t0
        err = self._gfx.submit(self._fn_texture, self._h_main, self._tex_struct)
        self._t_submitted = time.time()
        if HUD_JITTER_CSV.on:
            ref = self._shift_ref_next
            HUD_JITTER_CSV.row('submit', gpu_wait_ms=self._t_finish * 1000.0,
                               pose_age_ms=(self._t_submitted - self._t_pose) * 1000.0 if self._t_pose else None,
                               ref_x_mm=ref[0] * 1000.0 if ref else None, ref_y_mm=ref[1] * 1000.0 if ref else None)
        if self._late_shift_on() and self._shift_ref_next is not None:
            self._shift_after_submit(self._shift_ref_next)
        self._clear_gl_errors('HUD')
        if err != 0:
            raise RuntimeError("SetOverlayTexture error {}".format(err))

    def _gpu_wait(self):
        """
        GPU が描き終わるまで待つ。HUD_LATE_SHIFT が効いているときは finish で止まらず、フェンスを約 1ms ごとに見ながら
        その間も遠いオーバーレイのずらしを更新する (GPU 待ちが長くても、位置合わせはゲームの負荷に引っ張られない)。
        フェンスが使えなければ finish。
        """
        gfx = self._gfx
        if self._late_shift_on():
            fence = gfx.fence()
            if fence is not None:
                try:
                    t_end = time.time() + 0.25
                    while not gfx.fence_done(fence):
                        if time.time() > t_end:
                            break
                        self._late_shift_update()
                        time.sleep(0.001)
                    else:
                        return
                finally:
                    gfx.fence_delete(fence)
        gfx.finish()

    def _shift_after_submit(self, ref):
        """
        渡した絵の目 ref を、ずらしの基準の「待ち行列」に入れる。HUD_LATE_SHIFT_WAIT_COPY なら、SteamVR へのコピー
        (こちらの GL に積まれる) の後ろにフェンスを置き、それが終わってさらに HUD_LATE_SHIFT_SWITCH_VSYNC 回 vsync が来るまで、
        前の絵の基準のまま (_shift_resolve が順番に切り替える)。
        待ちが次に渡すまでより長くても、前の分を無理に切り替えない (行列にして、渡した順に切り替える)。
        """
        fence = self._gfx.fence() if HUD_LATE_SHIFT_WAIT_COPY else None
        # [フェンス, 目, 渡した時刻, (コピー完了時の vsync 番号, 時刻) または None]
        self._shift_pend.append([fence, ref, time.time(), None if fence else (_hud_vsync_count(), time.time())])
        while len(self._shift_pend) > 6:
            self._shift_pop(self._shift_pend.popleft(), False)
        self._late_shift_update()

    def _shift_pop(self, pend, record):
        """待ち行列から出した1件で、ずらしの基準を切り替える。"""
        if pend[0] is not None:
            self._gfx.fence_delete(pend[0])
            pend[0] = None
        self._shift_ref = pend[1]
        if HUD_JITTER_CSV.on:
            HUD_JITTER_CSV.row('switch', since_submit_ms=(time.time() - pend[2]) * 1000.0,
                               ref_x_mm=pend[1][0] * 1000.0, ref_y_mm=pend[1][1] * 1000.0)
        if record and self._stats_sec > 0:
            st = self._st
            st['cw_n'] = st.get('cw_n', 0) + 1
            st['cw_sum'] = st.get('cw_sum', 0.0) + (time.time() - pend[2])

    def _shift_resolve(self, force=False):
        """待ち行列の先頭から、切り替えてよいもの (force なら全部) を順に切り替える。"""
        gfx = self._gfx
        try:
            frame = _hud_display_timing()[0]
        except Exception:
            frame = 1.0 / 90.0
        n = int(HUD_LATE_SHIFT_SWITCH_VSYNC)
        c = None
        while self._shift_pend:
            pend = self._shift_pend[0]
            now = time.time()
            if not force:
                if pend[0] is not None:
                    if not gfx.fence_done(pend[0]) and now - pend[2] <= 0.25:
                        return
                    gfx.fence_delete(pend[0])
                    pend[0] = None
                    pend[3] = (_hud_vsync_count(), now)          # コピー完了。ここから vsync を数える
                if n > 0:
                    if c is None:
                        c = _hud_vsync_count()
                    c0, t0 = pend[3]
                    done = (now - t0 > (n + 1) * frame              # vsync の番号が進まない環境でも止まらない
                            or (c is not None and c0 is not None and c - c0 >= n) or now - pend[2] > 0.25)
                    if not done:
                        return
            self._shift_pop(self._shift_pend.popleft(), not force)

    def _late_shift_on(self):
        """上下左右のずらし (HUD_LATE_SHIFT) を使うとき: 'display' で描き続けていて、遠いオーバーレイが板の奥にある。"""
        return (bool(HUD_LATE_SHIFT) and self._h_far is not None and self._h_main == self._h_far
                and self._display_on() and bool(HUD_DISPLAY_CONTINUOUS) and self._hybrid_on())

    def _fixed_ref_on(self):
        """HUD_FIXED_REF (0.1.13) を使うとき: 'fakefar' でずらしが効いている。"""
        return bool(HUD_FIXED_REF) and self._late_shift_on()

    def _fixed_ref_eyes(self):
        """基準の目 E0 (両目の真ん中) に、まっすぐ前を向いた頭があるとしたときの目の位置。"""
        eo = self.depth.eye_offset
        e0 = (self.x + eo[0], self.y + eo[1], self.z + eo[2])
        self.depth._refresh_eyes()
        return self.depth.eyes_from(e0, ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0)), self.stereo)

    @staticmethod
    def _mid(eyes):
        n = float(len(eyes))
        return tuple(sum(e[i] for e in eyes) / n for i in range(3))

    def _late_shift_update(self):
        """
        遠いオーバーレイを、絵を作った目 _shift_ref と最新の予測の目 E の差だけ上下左右にずらす。
        虚像 V が見える場所 O = E + (V - E) * t,  t = (E.z - オーバーレイの z) / (E.z - 虚像の z)。
        目が横に d 動くと O は d * (1 - t) 動く (V によらず同じ = 平行移動で直せる)。
        'far' (虚像と同じ距離) では t = 1 なのでずらさない。前後の動き (拡大縮小) は直さない。
        """
        self._shift_resolve()
        if self._pose_full_fresh() is not None:
            return                                          # 0.1.11 'full': ずらしは別スレッドが計算して動かす
        ref = self._shift_ref
        if ref is None:
            return
        try:
            frame, photons = _hud_display_timing()
        except Exception:
            frame, photons = 1.0 / 90.0, 0.011
        lp = self._pose_from_thread()
        if lp is not None:
            p, lead = lp[2], lp[3]                          # 0.1.9: 別スレッドの計算結果を代入するだけ
        else:
            lead = self._shift_lead(frame, photons)
            try:
                p = _read_head_pose(lead)
            except Exception:
                p = None
        self._late_shift_apply(p, lead)

    def _late_shift_apply(self, p, lead):
        """姿勢 p (先読み lead で予測したもの) から、ずらし量を計算して遠いオーバーレイを動かす (描く側 / 'full' の別スレッドの両方から)。"""
        ref = self._shift_ref
        if p is None or ref is None:
            return
        e = self._mid(self.depth.eyes_from(tuple(float(v) for v in p[0]), p[1], self.stereo))
        fc, k = self._far_geom()
        eo = self.depth.eye_offset
        z_virtual = self.z + eo[2] - (max(eo[2], HudDepth.NEAR_LIMIT) + self.depth.distance)
        if e[2] - z_virtual < HudDepth.NEAR_LIMIT:
            return
        lim = float(HUD_LATE_SHIFT_MAX_M)
        if float(HUD_TEXTURE_FREEZE_HZ or 0.0) > 0.0:
            lim = max(lim, float(HUD_TEXTURE_FREEZE_SHIFT_MAX_M))   # 絵を絞っている間は絵が古いので、大きくずらす
        fz = fc[2]
        if self._fixed_ref_on():
            lim = max(lim, float(HUD_FIXED_REF_SHIFT_MAX_M))        # 0.1.13: 基準の目からの差を全部ずらすので大きめ
            if HUD_FIXED_REF_FOLLOW_Z:
                # 頭の前後の動きに合わせてオーバーレイも前後へ (目からの距離が変わらない = 見た目の大きさが変わらない)。
                # 虚像も同じだけ前後するとみなす (keep_size と同じ)。板より手前 (板の 2cm 奥まで) には出さない
                dz = _hud_clamp(e[2] - ref[2], -lim, min(lim, self.z - 0.02 - fc[2]))
                fz = fc[2] + dz
                z_virtual += dz
        r = 1.0 - (e[2] - fz) / (e[2] - z_virtual)
        dx = _hud_clamp((e[0] - ref[0]) * r, -lim, lim)
        dy = _hud_clamp((e[1] - ref[1]) * r, -lim, lim)
        m = openvr.HmdMatrix34_t()
        m.m[0][0] = m.m[1][1] = m.m[2][2] = 1.0
        m.m[0][3], m.m[1][3], m.m[2][3] = fc[0] + dx, fc[1] + dy, fz
        self._fn_transform(self._h_far, openvr.TrackingUniverseSeated, openvr.byref(m))
        self._shift_now = (dx, dy)
        if HUD_JITTER_CSV.on:
            HUD_JITTER_CSV.row('shift', eye_x_mm=e[0] * 1000.0, eye_y_mm=e[1] * 1000.0, ref_x_mm=ref[0] * 1000.0,
                               ref_y_mm=ref[1] * 1000.0, dx_mm=dx * 1000.0, dy_mm=dy * 1000.0, lead_ms=lead * 1000.0)
        now = time.time()
        gap = now - self._shift_t if self._shift_t else 0.0
        self._shift_t = now
        if self._stats_sec > 0:
            st = self._st
            if gap < 1.0:
                st['sh_gap'] = max(st.get('sh_gap', 0.0), gap)       # ずらしの更新が止まった最長の時間 (CPU が重いと伸びる)
                st['sh_gap10'] = st.get('sh_gap10', 0) + (1 if gap > 0.010 else 0)
            st['sh_n'] = st.get('sh_n', 0) + 1
            st['sh_max'] = max(st.get('sh_max', 0.0), math.sqrt(dx * dx + dy * dy))

    def _shift_lead(self, frame, photons):
        """
        ずらしの予測の先読み [秒]。HUD_LATE_SHIFT_VSYNC_TARGET なら「今書いた位置を SteamVR が使う画面が光る時刻」まで:
        次の vsync の HUD_LATE_SHIFT_RUNNING_START_SEC 前より前なら次の vsync、過ぎていればその次 (+ vsync から光るまで)。
        """
        lead = None
        if HUD_DISPLAY_PREDICT_SEC is not None:
            lead = float(HUD_DISPLAY_PREDICT_SEC)
        elif HUD_LATE_SHIFT_VSYNC_TARGET:
            try:
                r = _hud_vrsystem().getTimeSinceLastVsync()
                if isinstance(r, tuple) and r[0]:
                    to_v = frame - float(r[1]) % frame
                    if to_v < float(HUD_LATE_SHIFT_RUNNING_START_SEC):
                        to_v += frame
                    lead = to_v + photons
            except Exception:
                lead = None
        if lead is None:
            lead = 0.5 * frame + photons
        return max(0.0, min(0.1, lead + float(HUD_DEPTH_PREDICT_EXTRA_SEC)))

    def _late_shift_reset(self):
        """ずらしを使わなくなったら、遠いオーバーレイを元の位置に戻す。"""
        self._shift_resolve(force=True)
        self._shift_ref = None
        if self._shift_now is not None:
            self._shift_now = None
            if self._h_far is not None:
                fc, k = self._far_geom()
                self._place_one(self._h_far, fc, self.plate_w * self.mpp * k)

    def _clear_gl_errors(self, what):
        """
        SteamVR はテクスチャを受け取るとき、こちらの GL の環境で処理をする。そこで出た GL エラーが残っていると、
        次のこちらの GL 呼び出しのエラーに見えてしまうので、ここで取り除く (最初の1回だけ表示)。
        """
        codes = self._gfx.drain_errors()
        if codes and not self._gl_err_reported:
            self._gl_err_reported = True
            print("[HUD Warning] SteamVR が{}のテクスチャを受け取るときに GL エラー {} (表示は続けます)".format(what, codes))

    # ---------------------------------------------------------------- 部品(層)の絵
    def _render_indicator(self, key):
        bar_h, yaw_x, yaw_y, cross_x, cross_y, pov, yellow = key
        g = self.layout.ind
        img = Image.new('RGBA', g.size, (0, 0, 0, 0))
        if g.panel_img is not None:
            img.alpha_composite(g.panel_img, dest=g.panel_xy)
        p = g.glow_pad
        _hud_blit_ko(img, g.frame_g, (g.frame_xy[0] - p, g.frame_xy[1] - p))
        if bar_h > 0:
            _hud_blit_ko(img, self._bar_sprite(bar_h, yellow), (g.bar_x0 - p, g.bar_y1 - bar_h - p))
        if pov and g.pov_g is not None:
            _hud_blit_ko(img, g.pov_g, (g.pov_xy[0] - p, g.pov_xy[1] - p))
        _hud_blit_ko(img, g.yaw_g, (yaw_x - p, yaw_y - p))
        _hud_blit_ko(img, g.cross_g, (cross_x - p, cross_y - p))
        return img

    def _bar_sprite(self, bar_h, yellow):
        """スロットルバー (にじみ付き)。高さごとに作って使い回す。"""
        key = (bar_h, bool(yellow))
        img = self._bar_cache.get(key)
        if img is None:
            rgb = tuple(HUD_BAR_COLOR_YELLOW) if yellow else tuple(self.assets.bar_color)
            img = hud_glow(Image.new('RGBA', (self.layout.ind.bar_w, bar_h), rgb[:3] + (255,)))
            if len(self._bar_cache) > 1024:
                self._bar_cache.clear()
            self._bar_cache[key] = img
        return img

    def _render_row(self, index, color, texts=None):
        key = (index, color, texts)
        if key in self._row_img:
            return self._row_img[key]
        row = self.rows[index]
        geo = self.layout.row_geo[index]
        art = self.assets.row_art(row, color, self.layout.mult.get('notice', 1.0), texts)
        img = Image.new('RGBA', geo.size, (0, 0, 0, 0))
        ax = (geo.size[0] - art.width) // 2
        if geo.margin > 0:
            bb = art.getchannel('A').getbbox() if (row.get('part_on') or row.get('panel_fit')) else None   # 0.1.61: panel_fit = 文字の幅だけ
            if bb is not None:
                # 0.1.42: 部品ごとの 'on' がある段は、見えている部品の幅だけ薄板を敷く (空けてある場所は暗くしない)
                x0 = max(0, ax + bb[0] - geo.margin)
                x1 = min(geo.size[0], ax + bb[2] + geo.margin)
                img.alpha_composite(Image.new('RGBA', (max(1, x1 - x0), geo.size[1]), self.layout.panel_rgba), dest=(x0, 0))
            else:
                img.alpha_composite(Image.new('RGBA', geo.size, self.layout.panel_rgba))
        # 段の大きさはレイアウト時 (確保した幅) に決めてある。絵はその真ん中に置く
        _hud_blit_ko(img, art, (ax, (geo.size[1] - art.height) // 2))
        if len(self._row_img) > 256:
            self._row_img.clear()
        self._row_img[key] = img
        return img

    # ---------------------------------------------------------------- デバッグログの層
    LOG_MODE_OF_LAYER = ('normal', 'large')

    def _log_lines_of(self, serial, text, idx):
        """1回分のログを折り返した [(行, 色), ...] (通し番号と大きさごとに覚える)。"""
        r = self._log_wrap.get((serial, idx))
        if r is not None:
            return r
        color = tuple(HUD_LOG_COLOR)
        for word, c in HUD_LOG_COLOR_RULES:
            if word in text:
                color = tuple(c)
                break
        g = self.layout.logs[idx]
        try:
            lines = self.assets.fonts.wrap_line(text, g.font_px, g.text_w, max(1, int(HUD_LOG_WRAP_MAX)))
        except Exception:
            lines = [text[:80]]
        r = [(ln, color) for ln in lines]
        if len(self._log_wrap) > 400:
            self._log_wrap.clear()
        self._log_wrap[(serial, idx)] = r
        return r

    def _log_key(self, now, idx=0):
        """
        ログの層 idx (0 = 普通, 1 = 大きく) にいま出す行 (上から順の ((行, 色), ...))。出さなければ None。
        HUD_LOG.mode と合う層だけが行を持つ。変わったときだけ描き直す。
        """
        if idx >= len(self.layout.logs) or HUD_LOG.mode != self.LOG_MODE_OF_LAYER[idx]:
            return None
        g = self.layout.logs[idx]
        rows = []
        for serial, text in HUD_LOG.recent(now, g.n_lines, float(HUD_LOG_HOLD_SEC or 0.0)):
            rows.extend(self._log_lines_of(serial, text, idx))
        rows = rows[-g.n_lines:]
        return tuple(rows) if rows else None

    def show_splash(self):
        """起動時の表示 (システム名とバージョン) をもう一度出す。"""
        self._splash_t0 = time.time()

    def _splash_key(self, now):
        """起動時の表示の濃さ (0～20 の段階)。None = 出さない。"""
        if self.layout.splash is None:
            return None
        if self._splash_t0 is None:
            self._splash_t0 = now
        left = float(HUD_SPLASH_SEC) - (now - self._splash_t0)
        if left <= 0.0:
            return None
        fade = max(0.0, float(HUD_SPLASH_FADE_SEC))
        a = 1.0 if (fade <= 0.0 or left >= fade) else left / fade
        step = int(math.ceil(a * 20))
        return step if step > 0 else None

    def _log_line_art(self, text, color, idx):
        key = (text, color, idx)
        img = self._log_art.get(key)
        if img is None:
            g = self.layout.logs[idx]
            img = self.assets.fonts.render_line(text, color, g.font_px, g.pitch)
            img = hud_glow(img, HUD_LOG_OPACITY) if HUD_LOG_GLOW else hud_fade(img, HUD_LOG_OPACITY)
            if len(self._log_art) > 256:
                self._log_art.clear()
            self._log_art[key] = img
        return img

    def _render_log(self, rows, idx=0):
        """ログの層の絵。行は下詰め (いちばん下 = いちばん新しい行)。"""
        g = self.layout.logs[idx]
        img = Image.new('RGBA', g.size, (0, 0, 0, 0))
        tx, ty = g.text_xy
        first = g.n_lines - len(rows)
        arts = [self._log_line_art(t, c, idx) for t, c in rows]
        pa = int(round(255 * _hud_clamp(HUD_LOG_PANEL_ALPHA, 0.0, 1.0)))
        if g.panel_m > 0 and pa > 0:
            # 行ごとの薄板 (重なっても濃くならないよう、形を1枚のマスクに描いてから敷く)
            mask = Image.new('L', g.size, 0)
            d = ImageDraw.Draw(mask)
            m = g.panel_m
            for i, a in enumerate(arts):
                w = min(g.text_w, a.width - 2 * g.glow_pad)
                y0 = ty + (first + i) * g.pitch
                d.rectangle([tx - m, y0 - m, tx + w + m - 1, y0 + g.pitch + m - 1], fill=pa)
            panel = Image.new('RGBA', g.size, tuple(HUD_PANEL_COLOR[:3]) + (0,))
            panel.putalpha(mask)
            img.alpha_composite(panel)
        for i, a in enumerate(arts):
            _hud_blit_ko(img, a, (tx - g.glow_pad, ty + (first + i) * g.pitch - g.glow_pad))
        return img

    def _indicator_key(self, throttle, pitch, roll, yaw, pov, yellow):
        g = self.layout.ind
        t = _hud_clamp(throttle, 0.0, 1.0)
        yaw = _hud_clamp(yaw, -1.0, 1.0) * HUD_YAW_SIGN
        roll = _hud_clamp(roll, -1.0, 1.0) * HUD_ROLL_SIGN
        pitch = _hud_clamp(pitch, -1.0, 1.0) * HUD_PITCH_SIGN
        return (int(round(g.bar_inner_h * t)),
                int(round(g.box_cx + yaw * g.travel_x - g.yaw.width / 2.0)),
                int(round(g.box_cy - g.yaw.height / 2.0)),
                int(round(g.box_cx + roll * g.travel_x - g.cross.width / 2.0)),
                int(round(g.box_cy - pitch * g.travel_y - g.cross.height / 2.0)),
                bool(pov), bool(yellow))

    def _refresh_layers(self, ind_key, board_key, log_key=None, splash_key=None):
        """変わった層だけ作り直し、書き換える範囲(四角)を返す。"""
        rects = []
        for L in self._layers:
            if L.kind == 'indicator':
                vis, key = True, ind_key
            elif L.kind == 'row':
                key = board_key[L.index]
                vis = key[0]
            elif L.kind == 'log':
                key = log_key[L.index] if log_key else None
                vis = key is not None
            elif L.kind == 'splash':
                vis, key = splash_key is not None, splash_key
            else:
                vis, key = True, None
            state = (vis, key)
            if state == L.state:
                continue
            if not vis:
                L.img = None
            elif L.kind == 'indicator':
                L.img = self._render_indicator(key)
            elif L.kind == 'row':
                L.img = self._render_row(L.index, key[1], key[2])
            elif L.kind == 'log':
                L.img = self._render_log(key, L.index)
            elif L.kind == 'splash':
                L.img = L.static_img if key >= 20 else hud_fade_by(L.static_img, key / 20.0)
            else:
                L.img = L.static_img
            if L.rect is not None:
                rects.append(L.rect)
            if vis and L.img is not None:
                L.rect = (L.base[0], L.base[1], L.base[0] + L.img.width, L.base[1] + L.img.height)
                rects.append(L.rect)
            else:
                L.rect = None
            L.state = state
        return rects

    def _recomposite(self, rects):
        """rects を覆う範囲だけ、全部の層から合成し直して素材テクスチャに書く。"""
        rx0 = max(0, min(r[0] for r in rects))
        ry0 = max(0, min(r[1] for r in rects))
        rx1 = min(self.plate_w, max(r[2] for r in rects))
        ry1 = min(self.plate_h, max(r[3] for r in rects))
        if rx1 <= rx0 or ry1 <= ry0:
            return False
        out = Image.new('RGBA', (rx1 - rx0, ry1 - ry0), (0, 0, 0, 0))
        for L in self._layers:
            if L.rect is None or L.img is None:
                continue
            lx0, ly0, lx1, ly1 = L.rect
            ix0, iy0, ix1, iy1 = max(lx0, rx0), max(ly0, ry0), min(lx1, rx1), min(ly1, ry1)
            if ix1 <= ix0 or iy1 <= iy0:
                continue
            out.alpha_composite(L.img.crop((ix0 - lx0, iy0 - ly0, ix1 - lx0, iy1 - ly0)),
                                dest=(ix0 - rx0, iy0 - ry0))
        self._upload_region(out, rx0, ry0)
        return True

    # ---------------------------------------------------------------- 毎フレーム
    def update_hud_state(self, throttle_val=0.0, pitch_val=0.0, roll_val=0.0, yaw_val=0.0,
                         bmark_pressed=False, cece27_toggle=False, pov_mode=False, force=False,
                         signals=None, buttons=None, values=None):
        """
        入力値と信号を受け取って HUD を更新する (Joystick.update() から毎フレーム呼ばれる)。
          signals : {'sig:...': bool} 追加の信号
          buttons : {vJoyボタン番号: bool}  → 'vbtn:番号' の信号になる
          values  : {'名前': 値} 通知の段の 'text_fn' に渡す値 (例 'cruise_power')
        専用スレッドで描いているときは、値を預けるだけですぐ戻る (描くのはスレッド側)。
        """
        if not self.initialized or not self._visible:
            return
        args = (throttle_val, pitch_val, roll_val, yaw_val, bmark_pressed, cece27_toggle, pov_mode,
                dict(signals) if signals else None, dict(buttons) if buttons else None,
                dict(values) if values else None)
        if self._thread is not None:
            with self._lock:
                self._pending = args
                self._pending_force = self._pending_force or force
            return
        self._apply(args, force)

    # ---------------------------------------------------------------- 専用スレッド
    def _start_thread(self):
        """GL の環境をこのスレッドから外し、描画専用のスレッドに渡す。"""
        self._gfx.detach()
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._thread_main, name='hud_render')
        self._thread.daemon = True
        self._thread.start()
        self._pose_thread = threading.Thread(target=self._pose_thread_main, name='hud_pose')
        self._pose_thread.daemon = True
        self._pose_thread.start()

    def _pose_thread_main(self):
        """
        0.1.9 (検証用): HUD_POSE_THREAD の間、約 HUD_POSE_THREAD_INTERVAL_SEC ごとに頭の位置を2通りに予測して
        self._pose_latest = (計算した時刻, 絵用の姿勢, ずらし用の姿勢, ずらしの先読み) に入れる (タプルの代入なので途中の値は見えない)。
        絵用 = _display_predict_sec() 先、ずらし用 = _shift_lead() 先 (描く側で読むときと同じ先読み)。GL は使わない。
        """
        _hud_fine_timer()
        if HUD_THREAD_HIGH_PRIORITY:
            _hud_raise_thread_priority()
        err = 0
        while not self._stop.is_set():
            if not HUD_POSE_THREAD:
                self._pose_latest = None
                self._pose_full = None
                time.sleep(0.005)
                continue
            try:
                try:
                    frame, photons = _hud_display_timing()
                except Exception:
                    frame, photons = 1.0 / 90.0, 0.011
                p_tex = _read_head_pose(self._display_predict_sec())
                lead = self._shift_lead(frame, photons)
                p_shift = _read_head_pose(lead)
                if p_tex is not None and p_shift is not None:
                    self._pose_latest = (time.time(), p_tex, p_shift, lead)
                    if HUD_POSE_THREAD == 'full' and self._hybrid_on():
                        # 0.1.11 'full': 写し方 (視差・拡大縮小) とずらしもここで計算する。描く側はこの値を読むだけ
                        head = tuple(float(v) for v in p_tex[0])
                        self.depth.head, self.depth.rot = head, p_tex[1]
                        self.depth._refresh_eyes()
                        eyes_now = self.depth.eyes_from(head, p_tex[1], self.stereo)
                        maps = self._eye_maps(eyes_now, self._shown_dir or eyes_now)
                        self._pose_full = (time.time(), maps, self._mid(eyes_now))
                        if self._late_shift_on():
                            self._late_shift_apply(p_shift, lead)
                    else:
                        self._pose_full = None
            except Exception as e:
                err += 1
                if err <= 3:
                    print("[HUD Error] 頭の位置の別スレッド: {}: {}".format(type(e).__name__, e))
            time.sleep(max(0.0005, float(HUD_POSE_THREAD_INTERVAL_SEC)))

    def _pose_full_fresh(self):
        """0.1.11 'full' で、別スレッドの新しい計算結果 (時刻, 写し方, 絵を作った目) があればそれ、無ければ None。"""
        if HUD_POSE_THREAD != 'full':
            return None
        lf = getattr(self, '_pose_full', None)
        if lf is None or time.time() - lf[0] > float(HUD_POSE_THREAD_MAX_AGE_SEC):
            return None
        return lf

    def _pose_from_thread(self):
        """HUD_POSE_THREAD で、別スレッドの新しい計算結果があればそれ (タプル)、無ければ None (呼ぶ側がその場で読む)。"""
        if not HUD_POSE_THREAD:
            return None
        lp = getattr(self, '_pose_latest', None)
        if lp is None or time.time() - lp[0] > float(HUD_POSE_THREAD_MAX_AGE_SEC):
            return None
        return lp

    def _thread_main(self):
        _hud_fine_timer()
        if HUD_THREAD_HIGH_PRIORITY:
            _hud_raise_thread_priority()
        self._gfx.make_current()
        print("[HUD] 描き方: {}".format(self._draw_mode_text()))
        last = None
        while not self._stop.is_set():
            if self._hybrid_on():
                # 'hybrid': 2ms ごとにゲームの新しいフレームを確かめ (予約だけ)、vsync ごとに1回描く
                # 'display': ゲームは見ず、vsync ごとに SteamVR が画面を作る直前に1回描く
                now = time.time()
                if self._next_tick <= 0.0:
                    self._next_tick = self._hybrid_next_tick()
                if self._display_on() and HUD_DISPLAY_CONTINUOUS:
                    # 描き続ける: 間隔ごとに最新の予測で描いて渡す (SteamVR は画面を作る瞬間の最新の1枚を使う)
                    time.sleep(max(0.0005, float(HUD_DISPLAY_INTERVAL_SEC)))
                    if self._late_shift_on():
                        self._late_shift_update()          # 描く前にもずらしを最新に (コピー待ちの切り替えもここで見る)
                    if self._stats_sec > 0:
                        if self._comp_watch is None:
                            self._comp_watch = _HudCompositorWatch()
                        self._comp_watch.poll()            # SteamVR の合成自身が間に合っているか (統計)
                    self._next_tick = time.time()
                elif self._display_on():
                    time.sleep(max(0.0002, self._next_tick - now))
                else:
                    time.sleep(max(0.0005, min(float(HUD_GAME_POSE_POLL_SEC), self._next_tick - now)))
                    self._hybrid_poll()
                if time.time() < self._next_tick:
                    continue
                self._next_tick = self._hybrid_next_tick()
            elif _HUD_POSE.source == 'game':
                w = float(HUD_GAME_POSE_POLL_SEC)                          # ゲームの新しいフレームを待つ (姿勢が変われば描き直す)
                nxt = self._sync_next_time()
                if nxt is not None:
                    w = min(w, nxt - time.time())                          # 予約の時刻にも起きる
                time.sleep(max(0.0005, w))
            else:
                _hud_wait_next_frame()
            with self._lock:
                args, force = self._pending, self._pending_force
                self._pending_force = False
            if args is None:
                args = last
            if args is None:
                continue
            last = args
            if self._visible:
                self._apply(args, force)
        try:
            self._gfx.detach()
        except Exception:
            pass

    # ---------------------------------------------------------------- (0.1.37) パネル (段階 4)
    # パネルの絵は主スレッドが PIL で描き、panel_request で渡す。描画スレッド (GL の文脈を持つ側) が次の描画のときに
    # GL のテクスチャに上げ、HUD と同じ setOverlayTexture で渡す。届いたときだけ上げる (毎フレームは何もしない)。
    # 0.1.36 の SetOverlayRaw は途中から error 23 (RequestFailed) を返し続けたので、HUD と同じ仕組みにそろえた。
    def panel_stick(self, side, x, y, on=True):
        """(0.1.61) 主スレッドから: パネル side のスティックの位置 (-1〜1、右 +・上 +)。描画スレッドが点 (◎) をパネルの絵に重ねる。"""
        with self._lock:
            if getattr(self, '_panel_stick_req', None) is None:
                self._panel_stick_req = {}
            self._panel_stick_req[side] = (float(x), float(y), bool(on))

    def _panel_dot_image(self):
        """(0.1.61) 点の絵 (◎: 外の輪 + 中の塗り)。"""
        n = 64
        img = Image.new('RGBA', (n, n), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        col = tuple(PANEL_STICK_DOT_COLOR)
        d.ellipse([2, 2, n - 3, n - 3], outline=col, width=6)
        d.ellipse([n * 0.3, n * 0.3, n * 0.7 - 1, n * 0.7 - 1], fill=col)
        return img

    def _panel_compose(self, side, p):
        """(0.1.61) 描画スレッドで: パネルの絵 (p['tex']) とスティックの点 (◎) を、HUD と同じく出力のテクスチャ (FBO) に描いて渡す。
        点を別のオーバーレイにすると、同じ面の上で 2 枚が重なって矢印がちらついた (ユーザー 2026-12-04) ので、1 枚の絵にまとめる。
        絵か点の位置が変わったときだけ描く。出力は 2 枚を交互に使う (SteamVR が読んでいる最中の絵に描かない)。
        出力が作れない環境では、0.1.60 までと同じく絵をそのまま渡す (点は出ない)。"""
        if not p['shown'] or p.get('ver') is None:
            return
        st = (getattr(self, '_panel_stick_req', None) or {}).get(side)
        S = p['size'][1]
        asp = max(1.0, float(p.get('texel_aspect', 1.0)))
        dot = None
        if st is not None and st[2]:
            x, y = max(-1.0, min(1.0, st[0])), max(-1.0, min(1.0, st[1]))
            mag = math.hypot(x, y)
            if mag > 1.0:
                x, y = x / mag, y / mag
            r = S * 0.11 * float(PANEL_STICK_DOT_RANGE)           # 中心の円の半径 = 絵の高さの 0.11 (draw_panel_image の r_in)
            d = S * float(PANEL_STICK_DOT_SIZE)
            cx, cy = p['size'][0] / 2.0 + x * r / asp, S / 2.0 - y * r   # 絵は横に 1/asp に縮めてある (テクセルの縦横比で戻る)
            dot = (round(cx * 2) / 2.0, round(cy * 2) / 2.0, round(d / asp, 1), round(d, 1))
        key = (p['ver'], dot)
        if key == p.get('composed'):
            return
        gfx = self._gfx
        if p.get('outs') is None:
            try:
                p['outs'] = [gfx.new_output(p['size'][0], p['size'][1]) for _ in range(2)]
                p['ots'] = []
                for out in p['outs']:
                    ts = openvr.Texture_t()
                    ts.handle = int(gfx.output_texture(out))
                    ts.eType = gfx.texture_type
                    ts.eColorSpace = openvr.ColorSpace_Auto
                    p['ots'].append(ts)
                p['oi'] = 0
            except Exception as e:
                print("[Panel Warning] パネルの出力を作れないので、点 (◎) は出しません: {}: {}".format(type(e).__name__, e))
                p['outs'] = False
        if not p['outs']:
            if p.get('composed') is None or p['composed'][0] != p['ver']:
                err = gfx.submit(self._fn_texture, p['h'], p['ts'])
                if err:
                    print("[Panel Warning] パネル {} の setOverlayTexture error {}".format(side, err))
            p['composed'] = (p['ver'], None)
            return
        if getattr(self, '_panel_dot_tex', None) is None:
            img = self._panel_dot_image()
            self._panel_dot_tex = gfx.new_texture(img.size[0], img.size[1])
            gfx.upload(self._panel_dot_tex, img, 0, 0, img.size[1])
        p['oi'] = 1 - p['oi']
        out = p['outs'][p['oi']]
        W, H = p['size']
        gfx.begin_output(out, W, H, W, H, 1)
        gfx.set_eye(0)
        gfx.draw_textured(p['tex'], 0, 0, W, H)
        if dot is not None:
            cx, cy, dw, dh = dot
            gfx.draw_textured(self._panel_dot_tex, cx - dw / 2.0, cy - dh / 2.0, cx + dw / 2.0, cy + dh / 2.0, blend=True)
        gfx.end_output(out)
        gfx.finish()                                     # 描き終えてから渡す (小さい絵なので待ちは短い)
        err = gfx.submit(self._fn_texture, p['h'], p['ots'][p['oi']])
        if err:
            print("[Panel Warning] パネル {} の setOverlayTexture error {}".format(side, err))
        p['composed'] = key

    def panel_request(self, side, img, pos=None, width_m=None, tilt_deg=0.0, texel_aspect=1.0):
        """主スレッドから: パネルの絵 (PIL の RGBA) を渡す。img = None で隠す。(0.1.52) tilt_deg = 傾き [度]。
        (0.1.61) texel_aspect = テクセルの縦横比 (横長のパネル。width_m は横長にした後の幅)。"""
        with self._lock:
            if getattr(self, '_panel_req', None) is None:
                self._panel_req = {}
            self._panel_req[side] = (img, pos, width_m, tilt_deg, texel_aspect)

    def _panel_flush(self):
        """描画スレッドで: 届いたパネルの絵を GL のテクスチャに上げて渡す。テクスチャの大きさはパネルごとに同じ。"""
        req = getattr(self, '_panel_req', None)
        if getattr(self, '_panels', None) is None:
            self._panels = {}
        try:
            if req:
                self._panel_flush_req(req)
        finally:
            for side, p in list(self._panels.items()):  # 0.1.61: パネルの絵とスティックの点 (◎) を 1 枚に描いて渡す (変わったときだけ)
                try:
                    self._panel_compose(side, p)
                except Exception as e:
                    if not getattr(self, '_panel_dot_warned', False):
                        self._panel_dot_warned = True
                        print("[Panel Warning] スティックの点を出せません: {}: {}".format(type(e).__name__, e))

    def _panel_flush_req(self, req):
        """(0.1.61) _panel_flush の、届いたパネルの絵を上げる部分。"""
        with self._lock:
            items = list(req.items())
            req.clear()
        for side, (img, pos, width_m, tilt_deg, texel_aspect) in items:
            p = self._panels.get(side)
            try:
                if img is None:
                    if p is not None and p['shown']:
                        self.vroverlay.hideOverlay(p['h'])
                        p['shown'] = False
                    continue
                if p is None:
                    key = ('steam_vr_joystick_panel_' + side).encode('ascii')
                    result, h = self.vroverlay.createOverlay(key, key)
                    if result != 0:
                        raise RuntimeError("createOverlay failed with code {}".format(result))
                    tex = self._gfx.new_texture(img.size[0], img.size[1])
                    ts = openvr.Texture_t()
                    ts.handle = int(tex)
                    ts.eType = self._gfx.texture_type
                    ts.eColorSpace = openvr.ColorSpace_Auto
                    p = {'h': h, 'tex': tex, 'ts': ts, 'shown': False, 'place': None, 'size': img.size}
                    self._panels[side] = p
                    self._set_sort_order(h, int(HUD_OVERLAY_SORT_ORDER) + 2)
                if img.size != p['size']:
                    img = img.resize(p['size'])
                if pos is not None and (pos, width_m, tilt_deg) != p['place']:
                    self._place_one(p['h'], pos, width_m, tilt_deg)
                    p['place'] = (pos, width_m, tilt_deg)
                if texel_aspect != p.get('texel_aspect', 1.0):          # 0.1.61: 横長のパネル
                    try:
                        self.vroverlay.setOverlayTexelAspect(p['h'], float(texel_aspect))
                    except Exception as e:
                        print("[Panel Warning] パネルの縦横比を変えられません: {}".format(e))
                    p['texel_aspect'] = texel_aspect
                self._gfx.upload(p['tex'], img, 0, 0, p['size'][1])
                p['ver'] = (p.get('ver') or 0) + 1              # 0.1.61: 渡すのは _panel_compose (点を重ねて)
                if not p['shown']:
                    self.vroverlay.showOverlay(p['h'])
                    p['shown'] = True
            except Exception as e:
                print("[Panel Warning] パネル {} を描けません: {}: {}".format(side, type(e).__name__, e))

    def _panel_close(self):
        for p in (getattr(self, '_panels', None) or {}).values():
            for out in (p.get('outs') or []):                  # 0.1.61: 点を重ねる出力
                try:
                    self._gfx.delete_output(out)
                except Exception:
                    pass
            try:
                self.vroverlay.destroyOverlay(p['h'])
            except Exception:
                pass
            try:
                self._gfx.delete_texture(p['tex'])
            except Exception:
                pass
        self._panels = {}
        if getattr(self, '_panel_dot_tex', None) is not None:
            try:
                self._gfx.delete_texture(self._panel_dot_tex)
            except Exception:
                pass
            self._panel_dot_tex = None

    def _apply(self, args, force=False):
        """1回分の描画 (どちらのスレッドからでも同じ)。"""
        self._panel_flush()                    # 0.1.37: パネルの絵が届いていれば上げる
        (throttle_val, pitch_val, roll_val, yaw_val, bmark_pressed, cece27_toggle, pov_mode,
         signals, buttons, values) = args
        now = time.time()
        if self._mode_req:
            try:
                self._switch_mode()
                force = True
            except Exception as e:
                print("[HUD Error] 見せ方を切り替えられません: {}: {}".format(type(e).__name__, e))

        sig = {'sig:always': True, 'sig:font_test': bool(HUD_FONT_TEST),
               'sig:left_app_menu': bool(bmark_pressed), 'sig:cece27': bool(cece27_toggle),
               'sig:pov_mode': bool(pov_mode)}
        if values:
            self._values.update(values)
        self._values.setdefault('throttle', throttle_val)
        if signals:
            sig.update(signals)
        if buttons:
            for n, s in buttons.items():
                sig['vbtn:{}'.format(n)] = bool(s)
        self.board.set_signals(sig)
        # 段ごとに (出ているか, 色, 'text_fn' の文字)
        board_key = tuple((vis, col, hud_row_texts(self.rows[i], self._values, sig) if (vis and self.rows[i]['dynamic']) else None)
                          for i, (vis, col) in enumerate(self.board.update(now)))

        if self.debug and now - self._last_debug_time >= 1.0:
            self._last_debug_time = now
            print("[HUD Debug] thr={:.2f} pitch={:+.2f} roll={:+.2f} yaw={:+.2f} rows={} head={} map={} applies={}".format(
                throttle_val, pitch_val, roll_val, yaw_val, board_key, self.depth.head, self._map_key,
                self._apply_count))

        if self._thread is None and (not force) and (now - self._last_apply_time < self._min_interval):
            return

        try:
            ind_key = self._indicator_key(throttle_val, pitch_val, roll_val, yaw_val, pov_mode,
                                          self.board.is_any(HUD_BAR_YELLOW_WHEN))
            splash_key = self._splash_key(now)
            if splash_key is not None and HUD_SPLASH_HIDE_LOG:
                log_key = None
            else:
                log_key = [self._log_key(now, i) for i in range(len(self.layout.logs))]
            rects = self._refresh_layers(ind_key, board_key, log_key, splash_key)
            content_changed = bool(rects) and self._recomposite(rects)
            if content_changed:
                self._src_dirty = True
            if self._shift_now is not None and not self._late_shift_on():
                self._late_shift_reset()
            if self._fbo is None:
                if content_changed or force:
                    self._submit()
            elif self._hybrid_on():
                key = self._hybrid_maps()
                redraw = content_changed or force or key != self._map_key or getattr(self, '_freeze_pending', False)
                fz = float(HUD_TEXTURE_FREEZE_HZ or 0.0)
                if redraw and fz > 0.0 and not force and self._late_shift_on():
                    # JIT1: 絵の描き直しを fz 回/秒に絞る (ずらしは _late_shift_update がそのまま続ける)。
                    # 絞って描かなかった変更 (ログの行など) は _freeze_pending で覚えておき、次に描ける時に描く。
                    if now - getattr(self, '_t_freeze_draw', 0.0) < 1.0 / fz:
                        self._freeze_pending = True
                        redraw = False
                if redraw:
                    self._freeze_pending = False
                    self._t_freeze_draw = now
                    self._draw_output(key)
                    self._map_key = key
                    self._submit()
                    lat = self._t_submitted - self._t_pose if self._t_pose else 0.0
                    if 0.0 <= lat < 0.1:
                        self._lat_ema = lat if self._lat_ema is None else self._lat_ema * 0.9 + lat * 0.1
                    if self._stats_sec > 0:
                        st = self._st
                        st['submits'] += 1
                        st['dl_n'] = st.get('dl_n', 0) + 1
                        st['dl_sum'] = st.get('dl_sum', 0.0) + lat
                        st['dl_max'] = max(st.get('dl_max', 0.0), lat)
                        st['fin_sum'] = st.get('fin_sum', 0.0) + self._t_finish
                        if self._display_on():
                            self._stats_vsync_check(st)
            elif self._sync_active():
                # ゲームの画面と同じ vsync に出す: 新しいフレームの写し方は予約し、時刻が来たら描いて渡す
                key = self._eye_maps()
                self._sync_new_frame(key)
                due = self._sync_release()
                if due is not None:
                    self._shown_key = due[1]
                if self._shown_key is None:
                    self._shown_key = key
                if content_changed or force or due is not None or self._shown_key != self._map_key:
                    self._draw_output(self._shown_key)
                    self._map_key = self._shown_key
                    self._submit()
                    if due is not None:
                        self._stats_record(due[2], due[3])
                    else:
                        self._st['submits'] += 1 if self._stats_sec > 0 else 0
            else:
                key = self._eye_maps()
                self._pend.clear()
                self._shown_key = None
                if content_changed or force or key != self._map_key:
                    self._draw_output(key)
                    self._map_key = key
                    self._submit()
                    self._stats_on_submit()
            self._last_apply_time = now
            self._apply_count += 1
            self._stats_maybe_print()
        except Exception as e:
            for L in self._layers:
                L.state = None
            self._map_key = None
            self._error_count += 1
            if self._error_count <= 5 or self._error_count % 200 == 0:
                print("[HUD Error] update failed ({}x): {}: {}".format(
                    self._error_count, type(e).__name__, e))

    def show(self):
        if self.initialized:
            self._visible = True
            self._show_for_mode()

    def hide(self):
        if self.initialized:
            self._visible = False
            for h in (self._h_frame, self._h_edge, self._h_far):
                if h is not None:
                    self.vroverlay.hideOverlay(h)

    def close(self):
        th = getattr(self, '_thread', None)
        if th is not None:
            self._stop.set()
            th.join(1.0)
            self._thread = None
        pth = getattr(self, '_pose_thread', None)
        if pth is not None:
            pth.join(0.5)
            self._pose_thread = None
        try:
            for h in (self._h_frame, self._h_edge, self._h_far):
                if self.vroverlay is not None and h is not None:
                    try:
                        self.vroverlay.destroyOverlay(h)
                    except Exception:
                        pass
            self._h_frame = self._h_edge = self._h_far = self._h_main = None
            if self._gfx is not None:
                gfx = self._gfx
                try:
                    gfx.make_current()
                    self._panel_close()                # 0.1.37
                    for out in list(getattr(self, '_outs', ())):
                        gfx.delete_output(out)
                    for t in (self._tex, self._tex_edge):
                        if t is not None:
                            gfx.delete_texture(t)
                except Exception:
                    pass
                gfx.close()
                self._gfx = None
        finally:
            self.initialized = False


# ==============================================================================
# クォータニオン数学クラス
# ==============================================================================
class Quaternion:
    def __init__(self, w=1.0, x=0.0, y=0.0, z=0.0):
        self.w = float(w)
        self.x = float(x)
        self.y = float(y)
        self.z = float(z)

    @classmethod
    def from_matrix(cls, m):
        tr = m[0][0] + m[1][1] + m[2][2]
        if tr > 0:
            S = math.sqrt(tr + 1.0) * 2.0
            qw = 0.25 * S
            qx = (m[2][1] - m[1][2]) / S
            qy = (m[0][2] - m[2][0]) / S
            qz = (m[1][0] - m[0][1]) / S
        elif (m[0][0] > m[1][1]) and (m[0][0] > m[2][2]):
            S = math.sqrt(1.0 + m[0][0] - m[1][1] - m[2][2]) * 2.0
            qw = (m[2][1] - m[1][2]) / S
            qx = 0.25 * S
            qy = (m[0][1] + m[1][0]) / S
            qz = (m[0][2] + m[2][0]) / S
        elif m[1][1] > m[2][2]:
            S = math.sqrt(1.0 + m[1][1] - m[0][0] - m[2][2]) * 2.0
            qw = (m[0][2] - m[2][0]) / S
            qx = (m[0][1] + m[1][0]) / S
            qy = 0.25 * S
            qz = (m[1][2] + m[2][1]) / S
        else:
            S = math.sqrt(1.0 + m[2][2] - m[0][0] - m[1][1]) * 2.0
            qw = (m[1][0] - m[0][1]) / S
            qx = (m[0][2] + m[2][0]) / S
            qy = (m[1][2] + m[2][1]) / S
            qz = 0.25 * S
        return cls(qw, qx, qy, qz)

    @classmethod
    def from_euler(cls, yaw_deg, roll_deg, pitch_deg):
        cy = math.cos(math.radians(yaw_deg * 0.5))
        sy = math.sin(math.radians(yaw_deg * 0.5))
        cr = math.cos(math.radians(roll_deg * 0.5))
        sr = math.sin(math.radians(roll_deg * 0.5))
        cp = math.cos(math.radians(pitch_deg * 0.5))
        sp = math.sin(math.radians(pitch_deg * 0.5))

        qw = cr * cp * cy + sr * sp * sy
        qx = sr * cp * cy - cr * sp * sy
        qy = cr * sp * cy + sr * cp * sy
        qz = cr * cp * sy - sr * sp * cy
        return cls(qw, qx, qy, qz)

    def conjugate(self):
        return Quaternion(self.w, -self.x, -self.y, -self.z)

    def multiply(self, q):
        w1, x1, y1, z1 = self.w, self.x, self.y, self.z
        w2, x2, y2, z2 = q.w, q.x, q.y, q.z
        return Quaternion(
            w1*w2 - x1*x2 - y1*y2 - z1*z2,
            w1*x2 + x1*w2 + y1*z2 - z1*y2,
            w1*y2 - x1*z2 + y1*w2 + z1*x2,
            w1*z2 + x1*y2 - y1*x2 + z1*w2
        )

    def to_axis_angles_deg(self):
        norm = math.sqrt(self.w*self.w + self.x*self.x + self.y*self.y + self.z*self.z)
        if norm == 0:
            return 0.0, 0.0, 0.0

        w = self.w / norm
        x = self.x / norm
        y = self.y / norm
        z = self.z / norm

        if w < 0:
            w = -w
            x = -x
            y = -y
            z = -z

        w = max(-1.0, min(1.0, w))
        angle_rad = 2.0 * math.acos(w)
        angle_deg = math.degrees(angle_rad)

        pitch_deg = angle_deg * x
        roll_deg = angle_deg * y
        yaw_deg = angle_deg * z

        return pitch_deg, roll_deg, yaw_deg

    def to_rotation_vector_deg(self):
        """回転ベクトル(単位軸 × 角度[度])を (x, y, z) で返す。
        ワールド座標: x=右(ピッチ軸) / y=上(ヨー軸) / z=手前(ロール軸)。
        ※ 旧 to_axis_angles_deg は (1) y を roll・z を yaw と呼んでいた (物理的には y=ヨー, z=ロール)、
           (2) 角度に「単位軸」ではなくクォータニオンの x,y,z (= 軸 × sin(θ/2)) を掛けていたため、
               出力が θ·sin(θ/2) ≒ θ²/2 になり、小さい角度でほとんど反応せず、
               他の軸の回転量にも出力が左右された (軸ずれ・感度ムラの原因)。
           ここでは (2) を直し、角度に比例した出力にしている。"""
        norm = math.sqrt(self.w*self.w + self.x*self.x + self.y*self.y + self.z*self.z)
        if norm == 0:
            return 0.0, 0.0, 0.0
        w, x, y, z = self.w / norm, self.x / norm, self.y / norm, self.z / norm
        if w < 0:
            w, x, y, z = -w, -x, -y, -z
        sin_half = math.sqrt(x*x + y*y + z*z)
        if sin_half < 1e-9:
            return 0.0, 0.0, 0.0
        angle_deg = math.degrees(2.0 * math.atan2(sin_half, w))
        if JOY_LEGACY_SCALING:
            return angle_deg * x, angle_deg * y, angle_deg * z
        k = angle_deg / sin_half
        return k * x, k * y, k * z


# ==============================================================================
# ユーティリティ関数
# ==============================================================================
def get_controller_quaternion(controller):
    try:
        matrix = None
        if hasattr(controller, 'pose') and controller.pose is not None:
            if hasattr(controller.pose, 'mDeviceToAbsoluteTracking'):
                matrix = controller.pose.mDeviceToAbsoluteTracking

        if matrix is not None:
            return Quaternion.from_matrix(matrix)
    except Exception:
        pass

    yaw = getattr(controller, 'yaw', 0.0)
    roll = getattr(controller, 'roll', 0.0)
    pitch = getattr(controller, 'pitch', 0.0)
    return Quaternion.from_euler(yaw, roll, pitch)


# ==============================================================================
# 左コントローラーの「手首ピボット補正」 (スロットルの中心ズレ対策)
# ==============================================================================
# コントローラーの原点は手首より前にあるため、手首を支点に縦回転(ピッチ)させると
# 原点が弧を描き、手は動かしていないのに z が変化してスロットルが動いてしまう。
# 「コントローラー原点 → 手首」のローカル座標オフセット o を使い、
#     手首位置 = 原点位置 + R * o        (R = コントローラーの回転行列)
# を入力にすれば、回転だけでは値が動かなくなる。
# o は機種・持ち方で変わるので、下の値を直接書くか、キャリブレーションで求める:
#     joystick.start_throttle_pivot_calibration()   # 左グリップは離したまま、手首を支点に
#     (約3秒、縦・横・ひねりを大きめに回す)          # 腕自体は動かさない
#     joystick.finish_throttle_pivot_calibration()  # 結果が表示され、そのまま適用される
THROTTLE_PIVOT_OFFSET = (0.0, -0.03, 0.0)   # (x, y, z) メートル。(0,0,0) = 補正なし

# SteamVR のレンダーモデル部品 (コントローラー原点からの各部品の位置) から
# 「握り(handgrip)の中心」を自動取得してオフセットに使う。None = 使わない。
# 優先順位: 計測結果ファイル > レンダーモデル部品 > 上の THROTTLE_PIVOT_OFFSET
THROTTLE_REF_COMPONENT = 'handgrip'
THROTTLE_PIVOT_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'throttle_pivot.json')
# コンソールで C キー → 3秒後(振動1回)から5秒間計測 → 完了(振動2回)で保存・適用
PIVOT_CAL_DELAY_SEC = 3.0
PIVOT_CAL_RECORD_SEC = 5.0


def _device_index(ctr):
    i = ctr.id
    return int(i.value) if hasattr(i, 'value') else int(i)


def query_component_offset(ctr, comp_name):
    """SteamVR のレンダーモデルから、コントローラー原点→部品(comp_name)の位置(m)を得る。失敗時 None。"""
    try:
        vrsys = openvr.VRSystem()
        rm = openvr.VRRenderModels()
        idx = _device_index(ctr)
        model = vrsys.getStringTrackedDeviceProperty(idx, openvr.Prop_RenderModelName_String)
        # pyopenvr の版でシグネチャが違う:
        #   旧(同梱 1.0.0701): getComponentState(name, comp) -> (ok, controllerState, modeState, componentState)
        #   新(2.x)          : getComponentState(name, comp, controllerState, modeState) -> (ok, componentState)
        try:
            out = rm.getComponentState(model, comp_name)
        except TypeError:
            res = vrsys.getControllerState(idx)
            cstate = res[1] if isinstance(res, tuple) else res
            out = rm.getComponentState(model, comp_name, cstate, openvr.RenderModel_ControllerMode_State_t())
        if isinstance(out, tuple):
            ok, comp = out[0], out[-1]
        else:
            ok, comp = True, out
        if not ok:
            return None
        m = comp.mTrackingToComponentLocal.m
        o = (float(m[0][3]), float(m[1][3]), float(m[2][3]))
        if max(abs(v) for v in o) > 0.3 or max(abs(v) for v in o) < 1e-5:
            return None
        return o
    except Exception as e:
        print("[Throttle] レンダーモデル部品の取得に失敗: {}: {}".format(type(e).__name__, e))
        return None


class PivotCalibrator:
    """pose(回転R, 位置t) の列から、固定点(手首)に最も近づくローカルオフセット o を最小二乗で解く。
    R o - w = -t  (w = 手首の世界座標。未知) を 6 変数(o, w)として解く。"""

    def __init__(self):
        self.samples = []

    def add(self, m):
        R = [[m[i][j] for j in range(3)] for i in range(3)]
        t = [m[i][3] for i in range(3)]
        self.samples.append((R, t))

    def solve(self, ridge=1e-9):
        n = len(self.samples)
        if n < 30:
            return None, "サンプル不足 ({}件)".format(n)
        A = [[0.0] * 6 for _ in range(6)]
        B = [0.0] * 6
        for R, t in self.samples:
            for i in range(3):
                row = [R[i][0], R[i][1], R[i][2], 0.0, 0.0, 0.0]
                row[3 + i] = -1.0
                for a in range(6):
                    B[a] += row[a] * (-t[i])
                    for b in range(6):
                        A[a][b] += row[a] * row[b]
        for a in range(6):
            A[a][a] += ridge * n
        # ガウス消去
        M = [A[i][:] + [B[i]] for i in range(6)]
        for c in range(6):
            piv = max(range(c, 6), key=lambda r: abs(M[r][c]))
            if abs(M[piv][c]) < 1e-12:
                return None, "回転が足りません (特異)"
            M[c], M[piv] = M[piv], M[c]
            for r in range(c + 1, 6):
                f = M[r][c] / M[c][c]
                for k in range(c, 7):
                    M[r][k] -= f * M[c][k]
        x = [0.0] * 6
        for r in range(5, -1, -1):
            x[r] = (M[r][6] - sum(M[r][k] * x[k] for k in range(r + 1, 6))) / M[r][r]
        o = (x[0], x[1], x[2])
        if max(abs(v) for v in o) > 0.4:
            return None, "オフセットが大きすぎます {} (腕も動いた可能性)".format(tuple(round(v, 3) for v in o))
        return o, "ok"


# ==============================================================================
# スロットル制御クラス ( sensitivity 変数を追加 )
# ==============================================================================
class Throttle():

    def __init__(self, size=0.2, inverted=False, starting=0, sensitivity=1.0, enable_limiter=False):
        self.throttle_z = starting
        self.throttle_z_raw = starting 
        self.throttle_real_world_z = 0
        self.throttle_at_real_world_z = 0
        self.throttle_relative_zeroed = False
        self.throttle_grabbed = False
        self.invertion = -1 if inverted else 1
        self.size = size
        self.throttle_sensitivity = 1.4 # コンフィグ用感度設定変数
        self._last_delta = 0.0
        self.enable_limiter = enable_limiter  # スロットル専用リミッターを有効にするか
        self._limiter_bypassed = False        # リミッター超過後、緑に戻るまで自由操作にするフラグ
        self.cruise_active = False            # (0.1.42) クルーズ中か (Joystick が毎フレーム入れる)。クルーズ中はリミッターを止める

    @property
    def x(self):
        if self.size == 0:
            return 0
        val = self.throttle_z / self.size
        return max(0.0, min(1.0, val))

    def set_sensitivity(self, s):
        """(0.1.52) 感度を変える。変わったら、つかんでいる手の今の位置から測り直す (感度が変わった瞬間に出力が跳ばないように)。"""
        s = float(s)
        if s != self.throttle_sensitivity:
            self.throttle_sensitivity = s
            self.throttle_relative_zeroed = False
            self._last_delta = 0.0

    def grabbed(self):
        self.throttle_grabbed = True

    def ungrabbed(self):
        self.throttle_grabbed = False

    def reset_to_center(self):
        self.throttle_z = self.size * 0.5
        self.throttle_relative_zeroed = False

    def update(self, value):
        if self.throttle_grabbed:
            val_inv = value * self.invertion
            if not self.throttle_relative_zeroed:
                self.throttle_real_world_z = val_inv
                self.throttle_at_real_world_z = self.throttle_z
                self.throttle_relative_zeroed = True
            else:
                # 【修正】差分 (delta) に対して感度を乗算する
                delta = (val_inv - self.throttle_real_world_z) * self.throttle_sensitivity
                new_z = self.throttle_at_real_world_z + delta

                # ==============================================================
                # 【アクセラレータ・リミッターシステム】 (スロットル専用)
                # ==============================================================
                target_limit = self.size * THROTTLE_ACCEL_LIMIT_RATIO
                if self.enable_limiter and THROTTLE_ACCELERATOR_LIMITTER and not self.cruise_active:   # 0.1.42: 予約の CRUISE_MODE_ENABLED から
                    # スロットルが再び制限値以下（緑の領域）に戻ったらバイパスを解除
                    if self.throttle_z <= target_limit:
                        self._limiter_bypassed = False

                    if self._limiter_bypassed:
                        # すでにリミッターを超えており、まだ緑に戻っていない場合は自由に上下可能
                        self._last_delta = delta
                    else:
                        velocity = delta - self._last_delta
                        self._last_delta = delta

                        if new_z > target_limit:
                            thr = getattr(self, 'accel_threshold', THROTTLE_ACCEL_THRESHOLD)   # 0.1.47: 'throttle.accel_threshold'
                            if velocity < thr and self.throttle_z <= target_limit + 0.001:
                                new_z = target_limit
                            else:
                                # 勢いが足りているので、100%に飛ばさずアナログ操作のまま突破させる (緑に戻るまで自由)
                                self._limiter_bypassed = True
                else:
                    self._last_delta = delta

                self.throttle_z = new_z

                if self.throttle_z < 0:
                    self.throttle_z = 0
                elif self.throttle_z > self.size:
                    self.throttle_z = self.size
        else:
            self.throttle_relative_zeroed = False
            self._last_delta = 0.0


# ==============================================================================
# 仮想レバー（Virtual D-Pad）抽象化レイヤー
# ==============================================================================
class VirtualDPad:
    def __init__(self):
        self.enter_deadzone = 0.60
        self.exit_deadzone = 0.45
        self.disable_diagonal = False

        self.current_dir = 5
        self.last_dir = 5
        self.is_new_press = False

        self.pos_history = deque(maxlen=3)

        # Q29-3 調査用: 判定の中身 (動きは変えない。読むだけ)
        self.dbg_dist = 0.0          # 3 回平均の距離
        self.dbg_angle = 0.0         # 3 回平均の角度 [度] (atan2(y, x))
        self.dbg_threshold = self.enter_deadzone
        self.dbg_changes = 0         # 方向が変わった回数 (中立も1つの方向として数える)
        self.dbg_change_time = time.time()

    def _get_sector(self, angle_deg):
        if -22.5 <= angle_deg < 22.5:
            return 6
        elif 22.5 <= angle_deg < 67.5:
            return 9
        elif 67.5 <= angle_deg < 112.5:
            return 8
        elif 112.5 <= angle_deg < 157.5:
            return 7
        elif angle_deg >= 157.5 or angle_deg < -157.5:
            return 4
        elif -157.5 <= angle_deg < -112.5:
            return 1
        elif -112.5 <= angle_deg < -67.5:
            return 2
        elif -67.5 <= angle_deg < -22.5:
            return 3
        return 5

    def update(self, rx, ry):
        self.pos_history.append((rx, ry))
        avg_rx = sum(p[0] for p in self.pos_history) / len(self.pos_history)
        avg_ry = sum(p[1] for p in self.pos_history) / len(self.pos_history)

        distance = math.sqrt(avg_rx * avg_rx + avg_ry * avg_ry)
        self.dbg_dist = distance
        self.dbg_angle = math.degrees(math.atan2(avg_ry, avg_rx))
        self.dbg_threshold = self.enter_deadzone if self.current_dir == 5 else self.exit_deadzone

        if self.current_dir == 5:
            target_dir = 5 if distance < self.enter_deadzone else self._get_sector(math.degrees(math.atan2(avg_ry, avg_rx)))
        else:
            target_dir = 5 if distance < self.exit_deadzone else self._get_sector(math.degrees(math.atan2(avg_ry, avg_rx)))

        if self.disable_diagonal and target_dir in (7, 9, 1, 3):
            target_dir = 5

        self.is_new_press = (target_dir != 5) and (self.current_dir == 5)
        if target_dir != self.current_dir:
            now = time.time()
            self.dbg_changes += 1
            if DPAD_DEBUG_LOG:
                print("[DPAD] {} -> {}  R {:.2f} A {:+.1f} TH {:.2f} {}ms".format(
                    _DPAD_DIR_NAMES.get(self.current_dir, '?'), _DPAD_DIR_NAMES.get(target_dir, '?'),
                    distance, self.dbg_angle, self.dbg_threshold, int((now - self.dbg_change_time) * 1000)))
            self.dbg_change_time = now
        self.last_dir = self.current_dir
        self.current_dir = target_dir
        return self.current_dir


# ==============================================================================
# 入力の仮想化の層 (段階 1): 出力のバス InputBus  (0.1.19)
# ==============================================================================
# ■ 役目 (他の LLM 向け)
#   vJoy へ出す値を 1 か所に集める。入力の仮想化の層 (生の入力 → 名前つきの操作 → 命令 → 出力) の、いちばん出口側。
#   0.1.18 までは各所が VJoyDevice.set_button / set_axis を直接呼び、後から書いた値が残るだけだった。
#   InputBus は VJoyDevice と同じメソッド名を持つので、Joystick.__init__ で self.device と差し替えて使う
#   (知らない属性は元の VJoyDevice へそのまま渡す)。_virtualpad.py は変えなくてよい。
# ■ 決まり
#   - ボタン: 入力経路 (source、文字列) ごとに押下を持ち、どれか 1 つでも押していればオン (OR)。
#     source を書かない呼び出しは 'main' 経路。経路が 1 つだけなら 0.1.18 までと同じ動き (最後に書いた値)。
#   - 軸と POV: まだ経路を分けない (最後に書いた値)。軸のまとめ方 (深いほう など) は段階 4 で足す。
#   - vJoy へ書くのは値が変わったときだけ。書き込みは呼ばれたその場で行う (ボタンのイベントを遅らせない)。
#   - INPUT_BUS_REFRESH_SEC ごとに、今の値を全部書き直す (vJoy 側が外から初期化されたときの保険)。tick() が行う。
#   - self.buttons (番号 -> オンか) は OR 済みの値。HUD の通知 'vbtn:番号' はこれを読む (前は set_button の見張り)。
#   - スレッド: 書くのは Joystick.update() と同じスレッドだけ (wheel.py のイベントも同じスレッド)。HUD のスレッドは buttons を読むだけ。
INPUT_BUS_ENABLED = True                   # [CONFIG] True = vJoy への出力を InputBus 経由にする / False = 0.1.18 までの直接書き込み (比べる用)
INPUT_BUS_REFRESH_SEC = 1.0                # [CONFIG] この秒数ごとに、今の値を全部 vJoy に書き直す。0 = 書き直さない
INPUT_BUS_SKIP_SAME = True                 # [CONFIG] (0.1.20) True = 前に書いた値と同じなら vJoy に書かない / False = 呼ばれるたびに書く (0.1.18 までと同じ。切り分け用)


class InputBus(object):
    """vJoy への出力のバス。VJoyDevice と同じ set_button / set_axis / set_cont_pov を持つ (上の説明を参照)。"""
    DEFAULT_SOURCE = 'main'

    def __init__(self, device, refresh_sec=None):
        self._dev = device
        self.buttons = {}        # ボタン番号 -> OR 済みのオン / オフ (HUD の 'vbtn:番号' が読む)
        self._btn_src = {}       # ボタン番号 -> {経路の名前: 押しているか}
        self._btn_sent = {}      # ボタン番号 -> vJoy に最後に書いた値
        self.axes = {}           # 軸 (HID_USAGE_*) -> 今の値 (0x0000〜0x8000)
        self._axis_sent = {}     # 軸 -> vJoy に最後に書いた値
        self.povs = {}           # POV 番号 -> 今の値 (-1 = 中立、0〜35999)
        self._pov_sent = {}      # POV 番号 -> vJoy に最後に書いた値
        self.refresh_sec = float(INPUT_BUS_REFRESH_SEC if refresh_sec is None else refresh_sec)
        self._last_refresh = time.time()
        self.n_calls = 0         # set_* が呼ばれた回数 (bus_status 用)
        self.n_writes = 0        # 実際に vJoy へ書いた回数 (bus_status 用)
        self.n_fail = 0          # vJoy への書き込みが失敗した回数 (例外 / POV は戻り値 0)。bus_status 用
        self.last_fail = ''      # 最後の失敗の中身

    def __getattr__(self, name):
        # ここに無い属性 (rID, _sdk, reset など) は元の VJoyDevice へ渡す。
        if name == '_dev':
            raise AttributeError(name)
        return getattr(self._dev, name)

    # --- ボタン ---
    def set_button(self, b_id, value, source=None):
        """経路 source のボタン b_id を押す / 離す。OR した結果が変わったときだけ vJoy に書く。"""
        self.n_calls += 1
        if source is None:
            source = self.DEFAULT_SOURCE
        srcs = self._btn_src.get(b_id)
        if srcs is None:
            srcs = {}
            self._btn_src[b_id] = srcs
        srcs[source] = bool(value)
        merged = False
        for v in srcs.values():
            if v:
                merged = True
                break
        self.buttons[b_id] = merged
        if INPUT_BUS_SKIP_SAME and self._btn_sent.get(b_id) is merged:
            return True
        try:
            r = self._dev.set_button(b_id, merged)
        except Exception as e:
            self._note_fail('button {} = {}: {!r}'.format(b_id, merged, e))
            raise
        self._btn_sent[b_id] = merged
        self.n_writes += 1
        return r

    def release_source(self, source):
        """経路 source が押しているボタンを全部離す (経路を止めるとき用)。"""
        for b_id in list(self._btn_src.keys()):
            if self._btn_src[b_id].get(source):
                self.set_button(b_id, False, source)

    def button_sources(self, b_id):
        """ボタン b_id を今押している経路の名前の一覧 (調べる用)。"""
        return sorted(k for k, v in self._btn_src.get(b_id, {}).items() if v)

    # --- 軸 ---
    def set_axis(self, axis_id, value):
        """軸に値を出す。値が変わったときだけ vJoy に書く。"""
        self.n_calls += 1
        self.axes[axis_id] = value
        if INPUT_BUS_SKIP_SAME and self._axis_sent.get(axis_id) == value:
            return True
        try:
            r = self._dev.set_axis(axis_id, value)
        except Exception as e:
            self._note_fail('axis {:#x} = {}: {!r}'.format(axis_id, value, e))
            raise
        self._axis_sent[axis_id] = value
        self.n_writes += 1
        return r

    # --- POV (連続) ---
    def _write_pov(self, value, pov_id):
        # 0.1.18 までの Joystick._set_pov と同じ順で探す。どちらも無ければ何もしない。
        dev = self._dev
        if hasattr(dev, 'set_cont_pov'):
            return dev.set_cont_pov(value, pov_id)
        if hasattr(dev, '_sdk') and hasattr(dev._sdk, 'SetContPov'):
            return dev._sdk.SetContPov(int(value), dev.rID, int(pov_id))
        return None

    def set_cont_pov(self, value, pov_id=1):
        """連続 POV に値を出す (-1 = 中立)。値が変わったときだけ vJoy に書く。"""
        self.n_calls += 1
        self.povs[pov_id] = value
        if INPUT_BUS_SKIP_SAME and self._pov_sent.get(pov_id) == value:
            return True
        r = self._write_pov(value, pov_id)
        if r == 0 or r is False:
            # SetContPov は失敗しても例外を出さず 0 を返す。覚えずに、次の呼び出しでもう一度書く
            self._note_fail('pov {} = {}: 戻り値 {!r}'.format(pov_id, value, r))
            return r
        self._pov_sent[pov_id] = value
        self.n_writes += 1
        return r

    # --- 毎フレーム ---
    def tick(self, now=None):
        """Joystick.update() が毎フレーム呼ぶ。refresh_sec ごとに今の値を全部書き直す。"""
        if self.refresh_sec <= 0:
            return False
        if now is None:
            now = time.time()
        if now - self._last_refresh < self.refresh_sec:
            return False
        self._last_refresh = now
        self.refresh()
        return True

    def refresh(self):
        """今の値を全部 vJoy に書き直す (値は変えない)。"""
        for b_id, v in list(self._btn_sent.items()):
            self._dev.set_button(b_id, v)
        for axis_id, v in list(self._axis_sent.items()):
            self._dev.set_axis(axis_id, v)
        for pov_id, v in list(self._pov_sent.items()):
            self._write_pov(v, pov_id)

    def _note_fail(self, text):
        self.n_fail += 1
        self.last_fail = text

    def status_lines(self):
        """今の状態を文字の行にする (コマンド 'bus_status')。"""
        on = []
        for b_id in sorted(self.buttons.keys()):
            if self.buttons[b_id]:
                on.append("{}({})".format(b_id, '+'.join(self.button_sources(b_id))))
        lines = []
        lines.append("[Bus] 押下中のボタン (経路): {}".format(' '.join(on) if on else 'なし'))
        lines.append("[Bus] 軸: {}".format(' '.join(
            "{:#x}={}".format(a, self.axes[a]) for a in sorted(self.axes.keys())) or 'なし'))
        lines.append("[Bus] POV: {}".format(' '.join(
            "{}={}".format(p, self.povs[p]) for p in sorted(self.povs.keys())) or 'なし'))
        lines.append("[Bus] 呼び出し {} 回のうち vJoy へ書いたのは {} 回 (知っているボタン {} 個)".format(
            self.n_calls, self.n_writes, len(self.buttons)))
        lines.append("[Bus] 同じ値を省く: {} / 書き込みの失敗: {} 回{}".format(
            'する' if INPUT_BUS_SKIP_SAME else 'しない (毎回書く)', self.n_fail,
            (' (最後: ' + self.last_fail + ')') if self.last_fail else ''))
        return lines


# ==============================================================================
# 入力の仮想化の層 (段階 2a): 生の入力 → 名前つきの入力 → 割り当て → 命令 → バス  (0.1.21)
# ==============================================================================
# ■ 役目 (他の LLM 向け)
#   コントローラーの生の入力 (SteamVR のボタンのイベント、トリガーの値) を、名前つきの入力に変える。
#   名前つきの入力が変わったら、割り当て (DEFAULT_INPUT_BINDINGS) にある命令を呼び、命令がバス (InputBus) へ出す。
#   「生の値を軸として出す」も命令の 1 つ ('vjoy_axis')。割り当てに無い入力は、どこにも出ない。
#   0.1.20 までは VirtualPad (_virtualpad.py) が vJoy へ直接書いていた。その出力を、割り当ての既定値で同じに作る。
# ■ 名前つきの入力 (段階 2a で作るもの)
#   '<手>.<ボタン>'       押しているか (True / False)。<手> = left / right、<ボタン> = RAW_BUTTON_NAMES の名前
#   '<手>.trigger_touch'  トリガーに触れているか (wheel.py の set_trigger_touch_* から)
#   '<手>.trigger_value'  トリガーの値 0.0〜1.0 (Controller.axis、毎フレーム)
#   'right.stick_dir'     (0.1.22) 右スティックの方向。VirtualDPad.update の結果 (テンキーの並び 1〜9、5 = 中立)
#   'left.pov_mode'       (0.1.22) 十字キーを POV で出すか (左のメニューに触れている / 押しているなど。Joystick._update_pad_and_pov)
#   '<手>.trigger_half'   (0.1.23) トリガーの半押しの操作が成り立っているか (TriggerState のロックの決まりを通したもの)
#   '<手>.trigger_full'   (0.1.23) トリガーの引き切りの操作が成り立っているか (同上)
#   RAW_BUTTON_NAMES に無い SteamVR のボタンは '<手>.b<番号>' になる (割り当てが無いので何も出ない。0.1.20 までと同じ)
# ■ 割り当て (DEFAULT_INPUT_BINDINGS) の 1 行 = (入力の名前, 命令の名前, 引数の dict)。並び順 = 呼ぶ順。
#   段階 5 でプロファイル JSON から読む予定 (形は 01 の 3.3、命令は「命令名 + 引数」)。今はハードコード。
#   0.1.24 から、トリガーのボタン (1 / 9) の行は TRIGGER_BUTTON_BINDINGS にあり、default_input_bindings() が足す。
# ■ 命令 (InputLayer.COMMANDS)
#   'vjoy_button'      入力が True の間 vJoy のボタン args['button'] を押す。args['press_needs'] = 設定の名前 (config の属性) を
#                      書くと、その設定がオフのときは押さない (離すのはいつでも)。0.1.20 までの trigger_press_button などと同じ。
#   'vjoy_zone_button' スティックの押し込み。押した瞬間のスティックの位置の区画 (VirtualPad.get_trackpad_zone) のボタンを押す。
#                      離したら、その手の区画のボタン (左 4〜8 / 右 12〜16) を全部離す。args['hand'] = 'left' / 'right'
#   'vjoy_axis'        入力の値 (0.0〜1.0) を vJoy の軸 args['axis'] (HID_USAGE_* の名前) に出す。0x8000 倍して int
#   'vjoy_dpad'        (0.1.22) 'right.stick_dir' と 'left.pov_mode' から、POV args['pov'] か ボタン args['buttons'] (上 下 左 右) を出す。
#                      中身は Joystick._dpad_output (0.1.21 までの十字キーの出し方そのまま)。2 つの入力の両方に同じ行を割り当てる
#   'key'              (0.1.47) 入力が True の間、キーボードのキー args['key'] (KEY_SCANCODES の名前、または 'sc:0x1E' の形) を押す。
#                      args['keys'] = [...] なら同時押し (書いた順に押して、逆の順に離す)。Windows の SendInput にスキャンコードで送る
#                      (DirectInput で読むゲームにも届く)。ゲームの窓が前にないと届かない。AC8 の武器の直接選択用 (HOTAS の割り当てが無いので)。
#   'view'             (0.1.47) 入力が True の間、頭の向きを vJoy の RX / RY に出す (Joystick._view_rxry。基準は 'view.ref')。args は無し。
#   どの命令も、バスへの経路の名前は 'in:' + 入力の名前 (bus_status で見える)。
INPUT_BINDINGS_ENABLED = True              # [CONFIG] (0.1.21) True = 生の入力を InputLayer に通す / False = 0.1.20 まで (VirtualPad が vJoy へ書く。比べる用)

RAW_BUTTON_NAMES = [                       # SteamVR のボタン番号 → 名前つきの入力の名前 (手の名前の後ろ)
    (openvr.k_EButton_ApplicationMenu, 'menu'),
    (openvr.k_EButton_Grip, 'grip'),
    (openvr.k_EButton_SteamVR_Touchpad, 'stick_click'),
    (openvr.k_EButton_SteamVR_Trigger, 'trigger'),
    (openvr.k_EButton_A, 'a'),
]

TRIGGER_BUTTON_FROM = 'analog'             # [CONFIG] (0.1.24) トリガーのボタン 1 / 9 の出し方: 'analog' = アナログの値の引き切り ('<手>.trigger_full') /
                                           #   'steamvr' = SteamVR の「押した」イベント (0.1.23 まで。比べる用)

DEFAULT_INPUT_BINDINGS = [                 # [CONFIG] 割り当ての既定値 (入力の名前, 命令, 引数)。トリガーのボタンは TRIGGER_BUTTON_FROM で下の 2 組から選ぶ
    ('left.grip', 'vjoy_button', {'button': 2}),
    ('left.menu', 'vjoy_button', {'button': 3}),
    ('left.stick_click', 'vjoy_zone_button', {'hand': 'left'}),
    ('left.a', 'vjoy_button', {'button': 17}),
    ('right.grip', 'vjoy_button', {'button': 10}),
    ('right.menu', 'vjoy_button', {'button': 11}),
    ('right.stick_click', 'vjoy_zone_button', {'hand': 'right'}),
    ('right.a', 'vjoy_button', {'button': 18}),
    ('left.trigger_touch', 'vjoy_button', {'button': 31, 'press_needs': 'trigger_pre_press_button'}),
    ('right.trigger_touch', 'vjoy_button', {'button': 32, 'press_needs': 'trigger_pre_press_button'}),
    ('left.trigger_value', 'vjoy_axis', {'axis': 'HID_USAGE_SL0'}),
    ('right.trigger_value', 'vjoy_axis', {'axis': 'HID_USAGE_SL1'}),
    ('left.pov_mode', 'vjoy_dpad', {'pov': 1, 'buttons': [19, 20, 21, 22]}),     # 0.1.22: 十字キー (モードが変わったとき)
    ('right.stick_dir', 'vjoy_dpad', {'pov': 1, 'buttons': [19, 20, 21, 22]}),   # 0.1.22: 十字キー (方向が変わったとき)
]

TRIGGER_BUTTON_BINDINGS = {                # (0.1.24) トリガーのボタンの割り当て。TRIGGER_BUTTON_FROM で選ぶ
    'analog': [                            #   アナログの値の引き切り (TriggerState のロックを通る。段階 4 からの既定)
        ('left.trigger_full', 'vjoy_button', {'button': 1, 'press_needs': 'trigger_press_button'}),
        ('right.trigger_full', 'vjoy_button', {'button': 9, 'press_needs': 'trigger_press_button'}),
    ],
    'steamvr': [                           #   SteamVR の「押した」イベント (0.1.23 まで。押したと見なす深さは SteamVR が決める)
        ('left.trigger', 'vjoy_button', {'button': 1, 'press_needs': 'trigger_press_button'}),
        ('right.trigger', 'vjoy_button', {'button': 9, 'press_needs': 'trigger_press_button'}),
    ],
}


def default_input_bindings(button_from=None):
    """(0.1.24) 既定の割り当て = DEFAULT_INPUT_BINDINGS + トリガーのボタン (button_from、None なら TRIGGER_BUTTON_FROM)。"""
    want = TRIGGER_BUTTON_FROM if button_from is None else button_from
    key = want if want in TRIGGER_BUTTON_BINDINGS else 'analog'
    if key != want:
        print("[Input] Warning: トリガーのボタンの出し方 {!r} は知らない値です。'analog' にします".format(want))
    return list(TRIGGER_BUTTON_BINDINGS[key]) + list(DEFAULT_INPUT_BINDINGS)


# ■ プロファイル JSON (0.1.25、段階 5)
#   外側の形は非公開の作業メモ「01 の 3.3」で決めたもの (format / format_version / profile / settings / panels)。
#   入力の割り当ては一番外側の "input" に置く (3.3 にまだ無いキー。パネルの項目の中身と一緒に決め直す予定)。
#   {
#     "format": "vc-profile", "format_version": 1,
#     "profile": {"id": "default", "name": "既定", "note": ""},
#     "settings": {"input.trigger_half": 0.25, "input.trigger_full": 0.90, "input.trigger_release": 0.10,
#                  "input.trigger_button_from": "analog"},
#     "input": {
#       "base": "none",            ← "none" = 下の bindings だけ / "default" = コードの既定の割り当ての後ろに bindings を足す
#       "bindings": [ {"input": "right.trigger_full", "command": "vjoy_button", "args": {"button": 9}}, ... ]
#     }
#   }
#   - settings のキーは 04 の設定名 (input.trigger_half など)。書かないキーはコードの [CONFIG] の値になる。
#   - 知らない format / format_version、壊れた JSON は読まない (コードの既定で動く)。知らない命令・入力の名前は警告して、その行だけ使わない / そのまま使う。
#   - 割り当ての順 = 呼ぶ順。同じ入力に何行書いてもよい。
#   - (0.1.38) "input": {"unbind": ["left.trigger_value", ...]} = その入力の割り当てを全部外す (既定の割り当ても)。
#     入力そのものは名前つきの入力として残る (仮想化したまま、ゲームへの元の出力だけを止める)。
INPUT_PROFILE_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'profiles')   # プロファイルの置き場所
INPUT_PROFILE_FILE = 'default.json'        # [CONFIG] (0.1.25) 起動時に読むプロファイル (INPUT_PROFILE_DIR の中のファイル名、またはフルパス)。None = 読まずにコードの既定
INPUT_PROFILE_CONTINUE_LAST = True         # [CONFIG] (0.1.47) True = 前回最後に使ったプロファイル (users/vc_user.json の 'profile.last') を起動時に読む。
                                           #   そのファイルが profiles/ に無いときは INPUT_PROFILE_FILE。False = 0.1.46 まで (いつも INPUT_PROFILE_FILE)


def startup_profile_file():
    """(0.1.47) 起動時に読むプロファイルのファイル名 (前回のものを引き継ぐ)。"""
    if INPUT_PROFILE_CONTINUE_LAST:
        try:
            last = load_user_settings(None).get('profile.last')
            if last and os.path.exists(os.path.join(INPUT_PROFILE_DIR, os.path.basename(str(last)))):
                print("[Input] 前回のプロファイル {} を読みます (users/vc_user.json の profile.last)".format(last))
                return os.path.basename(str(last))
        except Exception as e:
            print("[Input] Warning: 前回のプロファイルを調べられません: {}".format(e))
    return INPUT_PROFILE_FILE


def load_input_profile(path):
    """(0.1.25) プロファイルの JSON を読み、InputLayer に渡す形 {'name', 'bindings', 'settings', 'path'} にする。
    読めない・形が違うときは理由を print して None を返す (呼ぶ側はコードの既定で続ける)。"""
    if not path:
        return None
    if not os.path.isabs(path):
        path = os.path.join(INPUT_PROFILE_DIR, path)
    if not os.path.exists(path):
        print("[Input] プロファイルがありません: {}。コードの既定の割り当てで動きます".format(path))
        return None
    try:
        with open(path, 'r', encoding='utf-8') as f:
            data = json.load(f)
    except Exception as e:
        print("[Input] Warning: プロファイルを読めません (JSON が壊れている?): {}: {}".format(path, e))
        return None
    if not isinstance(data, dict) or data.get('format') != 'vc-profile' or data.get('format_version') != 1:
        print("[Input] Warning: 知らない形のプロファイルなので読みません (format = 'vc-profile'、format_version = 1 だけ読む): {}".format(path))
        return None
    prof = data.get('profile') or {}
    name = prof.get('name') or prof.get('id') or os.path.basename(path)
    settings = data.get('settings') or {}
    inp = data.get('input') or {}
    base = inp.get('base', 'default')
    bindings = []
    if base == 'default':
        bindings = default_input_bindings(settings.get('input.trigger_button_from'))
    elif base != 'none':
        print("[Input] Warning: input.base = {!r} は知らない値です。'default' として読みます".format(base))
        bindings = default_input_bindings(settings.get('input.trigger_button_from'))
    unbind = inp.get('unbind') or []                     # 0.1.38
    if unbind:                                           # 0.1.46: 外すのは既定の割り当てだけ (下で足すプロファイルの行は外さない)
        drop = set(input_alias(str(n)) for n in unbind)
        before = len(bindings)
        bindings = [b for b in bindings if b[0] not in drop]
        print("[Input] {}: input.unbind で既定の割り当てを {} 行外しました ({})".format(
            os.path.basename(path), before - len(bindings), ', '.join(sorted(drop))))
    for i, row in enumerate(inp.get('bindings') or []):
        try:
            bindings.append((input_alias(str(row['input'])), str(row['command']), dict(row.get('args') or {})))
        except Exception as e:
            print("[Input] Warning: {} の input.bindings の {} 行目を読めません: {}".format(os.path.basename(path), i + 1, e))
    base_settings = dict(settings)
    over = load_user_settings(path)                       # 0.1.43: コンフィグメニューで変えた値 (users/profiles/<名前>.json)
    if over:
        settings = dict(settings)
        settings.update(over)
        print("[Config] {}: users/ に保存した設定を {} 個重ねました ({})".format(
            os.path.basename(path), len(over), ', '.join(sorted(over.keys()))))
    return {'name': name, 'bindings': bindings, 'settings': settings, 'path': path, 'settings_base': base_settings,
            'id': str(prof.get('id') or os.path.basename(path)),
            'panels': read_panel_definitions(data.get('panels'))}   # 0.1.29


# --- (0.1.43) ユーザーの設定ファイル (users/) ------------------------------------------------------------------
# 01 の 3.5: 変えた設定は自動でユーザーの JSON に保存し、以後それを使う。置き場所はリポジトリ直下の users/ (書けなければ media/users/)。
#   users/profiles/<プロファイルのファイル名>  {"format": "vc-user-settings", "format_version": 1, "settings": {...}}
#       プロファイルの settings に重ねる (プロファイルのファイルは書き換えない)。コンフィグメニューの「既定に戻す」でキーを消す。
#   users/vc_user.json  プロファイルによらない設定 ('hud.mode' など)。
USERS_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'users')   # [CONFIG] (0.1.43) ユーザーの設定の置き場所
USERS_DIR_FALLBACK = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'media', 'users')


def _users_dir():
    for d in (USERS_DIR, USERS_DIR_FALLBACK):
        try:
            if not os.path.isdir(d):
                os.makedirs(d)
            return d
        except Exception:
            continue
    return None


def _user_json_path(kind, profile_path=None):
    d = _users_dir()
    if d is None:
        return None
    if kind == 'profile':
        return os.path.join(d, 'profiles', os.path.basename(profile_path or 'none.json'))
    return os.path.join(d, 'vc_user.json')


def _read_user_json(path):
    try:
        if path and os.path.exists(path):
            with open(path, 'r', encoding='utf-8') as f:
                data = json.load(f)
            if isinstance(data, dict) and isinstance(data.get('settings'), dict):
                return dict(data['settings'])
    except Exception as e:
        print("[Config] Warning: {} を読めません: {}".format(path, e))
    return {}


def _write_user_json(path, settings):
    try:
        d = os.path.dirname(path)
        if not os.path.isdir(d):
            os.makedirs(d)
        tmp = path + '.tmp'
        with open(tmp, 'w', encoding='utf-8') as f:
            json.dump({'format': 'vc-user-settings', 'format_version': 1, 'settings': settings}, f,
                      ensure_ascii=False, indent=2, sort_keys=True)
        if os.path.exists(path):
            os.remove(path)
        os.rename(tmp, path)
        return True
    except Exception as e:
        print("[Config] Warning: {} に書けません: {}".format(path, e))
        return False


def load_user_settings(profile_path=None):
    """(0.1.43) profile_path があればそのプロファイルの上書き、無ければ vc_user.json の settings。"""
    return _read_user_json(_user_json_path('profile' if profile_path else 'user', profile_path))


def save_user_setting(key, value, profile_path=None, remove=False):
    """(0.1.43) 1 つの値を保存する (remove = True ならキーを消す)。返り値 = 書いたファイル (書けなければ None)。"""
    path = _user_json_path('profile' if profile_path else 'user', profile_path)
    if path is None:
        return None
    s = _read_user_json(path)
    if remove:
        s.pop(key, None)
    else:
        s[key] = value
    return path if _write_user_json(path, s) else None


DPAD_BUTTONS = None                        # [CONFIG] (0.1.45) None = 十字キーは POV だけ。[上, 下, 左, 右] = 十字キーモードでないとき
                                           #   (右パネルが無いとき) 右スティックの向きでこのボタンを押す (0.1.44 までは [19, 20, 21, 22])。
                                           #   プロファイルの 'dpad.buttons' が優先
INPUT_ALIASES = {                          # [CONFIG] (0.1.45) プロファイルに書ける別名 → 中の名前。ABXY は Touch 系のコントローラーの並び
    'left.x': 'left.a',                    #   (A・X = SteamVR の A ボタン、B・Y = アプリのメニューのボタン)。ほかのコントローラーでは
    'left.y': 'left.menu',                 #   違うかもしれないので、コンフィグの LOG ▸ BTN LOG の [BTN] の行で確かめる
    'right.b': 'right.menu',
}


def input_alias(name):
    """(0.1.45) 入力の別名を中の名前にする (知らない名前はそのまま)。"""
    return INPUT_ALIASES.get(name, name)


def list_input_profiles():
    """(0.1.25) INPUT_PROFILE_DIR の中の *.json を名前順に返す (N キーの切り替え用)。"""
    try:
        return sorted(n for n in os.listdir(INPUT_PROFILE_DIR) if n.lower().endswith('.json'))
    except Exception:
        return []

# ==============================================================================
# パネルの定義の読み込みと今の階層 PanelState  (0.1.29、段階 1: 画面にはまだ出さない)
# ==============================================================================
# ■ 決まり (正本は非公開の作業メモの「01 の 3.1〜3.3」。ここはそれをコードにしたもの)
#   - プロファイルの "panels": {"left_game": {"root", "folders"}, "right_game": {"items"}}。どちらも無くてもよい。
#   - スロットのキーは文字列 "1"〜"8"。"0" は中央 (何もしない) なので、書かれていたら警告して捨てる。
#   - 下の階層 (ルート以外のフォルダ) の "1" は「戻る」の予約。書かれていたら警告して捨てる。
#     (0.1.35) ゲームパネルの "8" は普通の項目。「8 = 次へ」の自動の階層はメニューパネルだけの決まり (01 の 3.2、段階 3)。
#   - (0.1.35) 項目の数 n = 書いた項目の数 (下の階層は「戻る」の 1 を足す)。360/n の扇形の 1〜n 番が選べる (Q19)。
#     n より大きい番号は届かないので警告する。1〜n の中で書いていない番号は「エラーの NONE」(選べない、01 の 3.1)。
#   - (0.1.35) 項目の "type": "NONE" = 選べない / "REST" = 選べるが何もしない (Q25)。書かなければ普通の項目。
#   - (0.1.35) 項目の "block_a": true = その項目を選んでいる間、そのパネルの側の A ボタンをゲームへ出さない (Q31、GEAR など)。
#   - 右パネルには階層が無い。フォルダを書いたら警告して捨て、項目は "items" の 1 つの表だけ。
#   - "folder" は、そのスロットを実行したときに入るフォルダの名前。無い名前・循環は警告して、その行を捨てる。
#   - PanelState が持つのは、今いる階層の道 (stack) と選んでいるスロット (selected) だけ。
#     プロファイルを切り替えると InputLayer ごと作り直すので、階層はルートから始まる (3.3)。
PANEL_SLOTS = ('1', '2', '3', '4', '5', '6', '7', '8')
PANEL_BACK_SLOT = '1'     # 下の階層で「戻る」


def _check_panel_folders(root, folders):
    """(0.1.29) ルートから届く 'folder' を調べる。指す先が無い行、フォルダの循環は警告して捨てる。ルートが無ければ空で作る。"""
    if root not in folders:
        folders[root] = {}

    def visit(name, path):
        for slot in list(folders.get(name, {}).keys()):
            target = folders[name][slot].get('folder')
            if target is None:
                continue
            target = str(target)
            if target not in folders:
                print("[Panel] Warning: フォルダ '{}' の '{}' が指す '{}' がありません。この行は捨てます".format(name, slot, target))
                del folders[name][slot]
            elif target in path:
                print("[Panel] Warning: フォルダ '{}' の '{}' が循環しています ('{}')。この行は捨てます".format(name, slot, target))
                del folders[name][slot]
            else:
                visit(target, path + [target])

    visit(root, [root])


def _read_panel_side(side, is_left):
    """(0.1.29) 左 (folders あり) か右 (items だけ) の一方を読み、{'root', 'folders'} にする。形が違えば None。"""
    if not isinstance(side, dict):
        print("[Panel] Warning: パネルの中身は {} の形で書いてください。このパネルは無しで続けます")
        return None
    if is_left:
        root = str(side.get('root', 'main'))
        raw_folders = side.get('folders') or {}
    else:
        root = 'main'
        if 'folders' in side:
            print("[Panel] Warning: right_game にフォルダは書けません。'folders' を捨てます")
        raw_folders = {root: side.get('items') or {}}
    if not isinstance(raw_folders, dict):
        print("[Panel] Warning: folders は {フォルダ名: {スロット: 項目}} の形で書いてください。このパネルは無しで続けます")
        return None
    folders = {}
    for fname, table in raw_folders.items():
        fname = str(fname)
        if not isinstance(table, dict):
            print("[Panel] Warning: フォルダ '{}' は {スロット: 項目} の形で書いてください。このフォルダは捨てます".format(fname))
            continue
        rows = {}
        for slot, row in table.items():
            slot = str(slot)
            if slot not in PANEL_SLOTS:
                print("[Panel] Warning: フォルダ '{}' のスロット '{}' は使えません (1〜8 だけ)。捨てます".format(fname, slot))
                continue
            if fname != root and slot == PANEL_BACK_SLOT:
                print("[Panel] Warning: 下の階層の '1' は「戻る」の予約なので書けません (フォルダ '{}')。捨てます".format(fname))
                continue
            if not isinstance(row, dict):
                print("[Panel] Warning: フォルダ '{}' のスロット '{}' の項目は {} の形で書いてください。捨てます".format(fname, slot))
                continue
            if not is_left and 'folder' in row:
                print("[Panel] Warning: 右パネルの項目にフォルダは書けません (スロット '{}')。'folder' を捨てます".format(slot))
                row = dict((k, v) for k, v in row.items() if k != 'folder')
            rows[slot] = row
        n = len(rows) + (0 if fname == root else 1)
        for slot in sorted(rows.keys()):
            if int(slot) > n:
                print("[Panel] Warning: フォルダ '{}' の '{}' は届きません (項目は {} 個なので 1〜{} 番だけ選べる。空きは NONE で埋める)".format(
                    fname, slot, n, n))
        folders[fname] = rows
    _check_panel_folders(root, folders)
    latch = side.get('latch', True)                        # 0.1.43
    if not isinstance(latch, bool):
        print("[Panel] Warning: パネルの latch は true か false で書いてください (今の値 {!r})。true を使います".format(latch))
        latch = True
    return {'root': root, 'folders': folders, 'latch': latch}


def read_panel_definitions(raw):
    """(0.1.29) プロファイルの "panels" を読む。返り値 = {'left_game': 定義 か None, 'right_game': 定義 か None}。
    'panels' が無ければ None (パネル無しで続ける)。形が違えば警告して None。"""
    if raw is None:
        return None
    if not isinstance(raw, dict):
        print("[Panel] Warning: panels は {'left_game': ..., 'right_game': ...} の形で書いてください。パネルは無しで続けます")
        return None
    left = _read_panel_side(raw['left_game'], True) if 'left_game' in raw else None
    right = _read_panel_side(raw['right_game'], False) if 'right_game' in raw else None
    return {'left_game': left, 'right_game': right}


class PanelState(object):
    """(0.1.29) 1 枚のパネルの今の階層 (stack) と選んでいるスロット (selected)。画面にはまだ出さない (段階 1)。
    execute() は選んでいるスロットを実行した結果を (動き, 中身) で返す:
      ('none', None)    何もしない (スロット 0、空き、選んでいない)
      ('item', 項目)    項目を実行する (中身は JSON の項目の dict)
      ('enter', 名前)   フォルダに入った (stack を進めた)
      ('back', None)    1 つ上の階層へ戻った (stack を戻した)
      ('rest', None)    REST (選べるが何もしない)
    """

    def __init__(self, side_name, defs):
        self.side_name = side_name
        self.root = defs['root']
        self.folders = defs['folders']
        self.stack = [self.root]        # 今いる階層の道 (先頭 = ルート)
        self.latch = bool(defs.get('latch', True))   # 0.1.43: False = スティックを中央に戻すと選びが消える (パネル全体の既定)
        self.latched = None             # 0.1.43: 最後に選んだ「残る」項目 (latch: false の項目から戻るときの行き先)
        self.selected = None            # 選んでいるスロット (文字列)、無ければ None

    def table(self):
        return self.folders.get(self.stack[-1], {})

    def slot_count(self):
        """(0.1.35) 今の階層の項目の数 (扇形の数 n) = 書いた項目の数。下の階層は「戻る」の 1 を足す (01 の Q19)。"""
        n = len(self.table()) + (1 if len(self.stack) > 1 else 0)
        return max(1, min(8, n))

    def slot_kind(self, slot):
        """(0.1.35) スロットの種類: 'back' / 'error_none' (書いていない) / 'none' / 'rest' / 'folder' / 'item'。"""
        if len(self.stack) > 1 and slot == PANEL_BACK_SLOT:
            return 'back'
        row = self.table().get(slot)
        if row is None:
            return 'error_none'
        t = str(row.get('type', '')).upper()
        if t == 'NONE':
            return 'none'
        if t == 'REST':
            return 'rest'
        return 'folder' if row.get('folder') is not None else 'item'

    def selectable(self, slot):
        return self.slot_kind(slot) not in ('error_none', 'none')

    def select(self, slot):
        """スロットを選ぶ。'0' と知らないスロットは、選んでいない扱いにする。"""
        slot = str(slot)
        self.selected = slot if slot in PANEL_SLOTS else None
        return self.selected

    def execute(self):
        slot = self.selected
        if slot is None:
            return ('none', None)
        kind = self.slot_kind(slot)
        if kind == 'back':
            self.stack.pop()
            self.selected = None            # 0.1.33: 階層が変わったら選びを消す
            return ('back', None)
        if kind in ('error_none', 'none'):
            return ('none', None)
        if kind == 'rest':
            return ('rest', None)
        row = self.table().get(slot)
        target = row.get('folder')
        if target is not None:
            self.stack.append(str(target))
            self.selected = None                # 0.1.33: 階層が変わったら選びを消す
            return ('enter', str(target))
        return ('item', row)


def build_panel_states(profile):
    """(0.1.29) プロファイルの panels から {'left_game': PanelState, 'right_game': PanelState} を作る。無ければ空の dict。"""
    defs = (profile or {}).get('panels') or {}
    out = {}
    if defs.get('left_game'):
        out['left_game'] = PanelState('left_game', defs['left_game'])
    if defs.get('right_game'):
        out['right_game'] = PanelState('right_game', defs['right_game'])
    if out:
        try:                                             # 0.1.46: パッドの印 (draw_panel_image が見る)
            side, gmap = read_panel_glyph_settings((profile or {}).get('settings'))
        except Exception as e:
            print("[Panel] Warning: パッドの印の設定を読めません: {}".format(e))
            side, gmap = 'off', {}
        for ps in out.values():
            ps.glyph_side, ps.glyph_map = side, gmap
    return out


PANEL_STICK_DEADZONE = 0.60  # [CONFIG] (0.1.30) 倒した量 (0〜1) がこれ以上になったら選ぶ (それ未満では選びを変えない。選んだ項目は残る)。'panel.stick_deadzone' (0.1.55)
PANEL_STICK_RELEASE = 0.45   # [CONFIG] (0.1.35) 一度倒したあと、これ未満に戻るまでは倒したままとみなす (01 の Q19、VirtualDPad と同じ)。'panel.stick_release' (0.1.55)
PANEL_TILT_EXEC = 'centre'   # [CONFIG] (0.1.53) 右パネルの「倒して実行する項目」の決め方 (連絡箱 #154/006)。'panel.tilt_exec' (0.1.54)
                             #   'centre' = 0.1.52 まで (中央から倒した瞬間と、倒したまま隣の項目へ滑ったときに実行。PANEL_STICK_RELEASE 未満まで戻すと次を実行できる)
                             #   'threshold' = 倒し量が PANEL_TILT_EXEC_MIN を越えた瞬間に実行。PANEL_TILT_EXEC_MIN - PANEL_TILT_REARM_MARGIN を下回ったら
                             #   再装填 (中央まで戻さなくてよい。決定 B、ユーザー 2026-12-01)
PANEL_TILT_EXEC_MIN = 0.80   # [CONFIG] (0.1.53) 'threshold': 実行の閾値 T (倒し量 0〜1)。'panel.tilt_exec_min' (0.1.54)
PANEL_TILT_REARM_MARGIN = 0.05   # [CONFIG] (0.1.53) 'threshold': T からこれだけ戻したら再装填する幅 (T ちょうどで揺れて実行が連発しないため)。'panel.rearm_margin'
                                 #   大きくしすぎない: 戻しが大きいと、押し直すときに角度がずれて隣の項目を選ぶ (ユーザーの体験、#154/006)
PANEL_TILT_SLIDE_EXEC = False    # [CONFIG] (0.1.53) 'threshold': True = T を越えたまま隣の項目へ滑り込んでも実行する / False = しない。'panel.slide_exec'
                                 #   (一度 T - 幅 を下回ってから越えた項目だけ実行)。決定 B とは別の選択肢 (#154/006)
PANEL_PRESS_SEC = 0.10       # [CONFIG] (0.1.34) パネルの項目でボタンを出すとき、押している時間 [秒] (0.1.41: 押しっぱなしのときは、これが最短の時間)
PANEL_TILT_EXECS = ('centre', 'threshold')
PANEL_ITEM_HOLD = True       # [CONFIG] (0.1.41) True = 実行した操作 (トリガーの半押し / スティックを倒したまま) を続けている間、項目のボタンを押したままにする。
                             #   False = 0.1.40 まで (PANEL_PRESS_SEC だけ押して離す)。項目ごとに "hold": true / false でも決められる
PANEL_ITEM_COMMANDS = ('vjoy_button', 'brake', 'cruise', 'config', 'key', 'view')   # (0.1.34) パネルの項目に書ける命令 (0.1.42: 'brake' と 'cruise' は DriveAssist。0.1.43: 'config' = コンフィグモードへ。0.1.47: 'key' = キーボード、'view' = 頭の向きを RX / RY へ)
PANEL_ITEM_HUD_MARKS = ('mnvr', 'brake')  # (0.1.42) 項目の "hud" に書ける印 (そのボタンを押している間 'sig:<印>' が入る)


def assist_cfg(owner, key, default):
    """(0.1.54) owner (Joystick) の assist.cfg (プロファイルとコンフィグのメニューで変えた値) から key を読む。無ければ default。"""
    c = getattr(getattr(owner, 'assist', None), 'cfg', None) or {}
    return c.get(key, default)


def panel_slot_from_stick(x, y, n, deadzone=None):
    """(0.1.30) スティックの (x, y) (右 +、上 +) から選ぶスロット '1'〜'n' を返す。
    項目 1 が真上、時計回りに 360/n の扇形 (01 の Q19)。倒し量が deadzone 未満なら None (選びを変えない)。"""
    if deadzone is None:
        deadzone = PANEL_STICK_DEADZONE
    if n < 1 or math.hypot(x, y) < deadzone:
        return None
    sector = 360.0 / n
    ang = math.degrees(math.atan2(x, y)) % 360.0            # 真上 = 0、時計回り
    idx = int(((ang + sector / 2.0) % 360.0) // sector)      # 項目 1 の扇形を真上に中心づける
    return str(idx + 1)


# ==============================================================================
# 入力の仮想化の層 (段階 3): トリガーの状態機械 TriggerState  (0.1.23)
# ==============================================================================
# ■ 決まり (正本は非公開の作業メモの「01 の 3.6 トリガーのロック」。ここはそれをコードにしたもの)
#   - 判定はアナログの値 (Controller.axis) だけで行う。SteamVR の「押した」イベントは混ぜない。平均も取らない。
#   - 区間 (ヒステリシス): 値が TRIGGER_HALF 以上で「半押しの区間」、TRIGGER_FULL 以上で「引き切りの区間」に入る。
#     どちらも、値が TRIGGER_RELEASE 以下に戻るまで出ない (その間の小さな揺れでは出入りしない)。
#   - ロック: 割り当てのある操作のうち、先に成り立ったものをすぐ実行する。トリガーが TRIGGER_RELEASE 以下に戻るまで、
#     同じトリガーの別の操作は成り立たない。半押しに割り当てがあれば、引き切っても引き切りは成り立たない
#     (例: 右パネルで GEAR を選んでいる間は GUN が出ない)。半押しに割り当てが無ければ、引き切ったときに引き切りが成り立つ。
#     同じ更新で両方の区間に入ったら半押しを先にする。
#   - 解除の直後: 戻ったと決まった更新では、新しい操作を成り立たせない (受付は次の更新から)。
#   - 長押しの続き (機銃など) は、成り立った操作の側の決まりに任せる。ここは「どれが成り立っているか」だけを持つ。
#   - (0.1.26 / 0.1.28) 二段: TRIGGER_MODE (プロファイルでは settings の 'input.trigger_mode') で選ぶ。
#       'lock'   上のロック (既定)。
#       'both'   半押しと引き切りがそれぞれ成り立つ。引き切っている間も半押しは成り立ったまま (A を押したまま 9 番も)。
#       'switch' 切り替わる二段。引き切りが成り立ったら半押しを外す (A を離して 9 番だけ)。戻るまで引き切りのまま。
#     二段 ('both' / 'switch') の半押しは、すぐには出さない: 値が TRIGGER_HALF_DELAY_SEC の間、半押しの区間にとどまったら出す。
#     その前に引き切りの区間に入ったら、その引き (戻るまで) では半押しを出さない (引き切りたいときに A が先に一瞬出るのを避ける)。
#     待ちの間に TRIGGER_RELEASE 以下へ戻したら、半押しを TRIGGER_TAP_HOLD_SEC だけ出す (軽く叩いたときも半押しとして効く)。
#     どちらも TRIGGER_RELEASE 以下に戻ると外れる。今はプロファイル全体で 1 つ。パネルの項目ごとに変えるのは、
#     パネルの項目の JSON を決めるときに足す。
#   - (0.1.26) 振動: TRIGGER_HAPTIC = True (プロファイルでは 'input.trigger_haptic') なら、半押しが成り立ったとき、
#     または半押しに割り当てがあるトリガーで引き切りが成り立ったときに、そのコントローラーを 1 回短く震わせる。
#     引き切りだけの割り当て (ふつうの射撃) では震わせない (トリガーの底の手応えで分かるため)。
#     ゲーム側の振動を拾う仕組みを作るときに、この振動と混ぜるかどうかを決める (今は別々)。
TRIGGER_HALF = 0.25                        # [CONFIG] (0.1.23) 半押しの区間に入る値 (出発点の例。実機で直す)
TRIGGER_FULL = 0.90                        # [CONFIG] (0.1.23) 引き切りの区間に入る値 (出発点の例)
TRIGGER_RELEASE = 0.10                     # [CONFIG] (0.1.23) 戻ったと見なす値。ロックもここで外れる (クルーズのダブルクリックのしやすさにも効く)
TRIGGER_MODE = 'lock'                      # [CONFIG] (0.1.28) 'lock' / 'both' / 'switch' (上の説明)。プロファイルの 'input.trigger_mode' が優先
TRIGGER_HALF_DELAY_SEC = 0.15              # [CONFIG] (0.1.28) 二段で半押しを出すまでの待ち [秒]。短いと引き切るときに A が出やすく、長いと半押しが遅れる。
                                           #   プロファイルの 'input.trigger_half_delay' が優先。'lock' では使わない (ロックの決まりを変えないため)
TRIGGER_TAP_HOLD_SEC = 0.08                # [CONFIG] (0.1.28) 二段で、待ちの間に戻したときに半押しを出しておく時間 [秒]
TRIGGER_MODES = ('lock', 'both', 'switch')
TRIGGER_HAPTIC = True                      # [CONFIG] (0.1.26) 半押しが成り立ったときに震わせるか (上の説明)。プロファイルの 'input.trigger_haptic' が優先
TRIGGER_HAPTIC_STRENGTH = 3999             # [CONFIG] (0.1.26) 1 回のパルスの長さ [マイクロ秒] (triggerHapticPulse に渡す値。最大 3999。区画の振動は 1000)。
                                           #   0.1.27: 1500 では弱すぎた (実機) ので最大に
TRIGGER_HAPTIC_PULSES = 4                  # [CONFIG] (0.1.27) 1 回の合図で続けて出すパルスの数 (多いほど長く強く感じる)。1 = 0.1.26 と同じ短さ
TRIGGER_HAPTIC_INTERVAL_SEC = 0.012        # [CONFIG] (0.1.27) パルスの間隔 [秒] (タイマーで出すので 60Hz のループは止めない)


class TriggerState(object):
    """1 本のトリガーの区間とロック (上の決まり)。update() を毎フレーム 1 回呼ぶ。"""

    def __init__(self):
        self.value = 0.0
        self.half_zone = False     # 半押しの区間にいるか (ヒステリシス込み)
        self.full_zone = False     # 引き切りの区間にいるか
        self.fired = None          # 今成り立っている操作: None / 'half' / 'full' (二段のときは引き切りを優先して 1 つ)
        self._half_since = None    # (0.1.28) 二段: 半押しの区間に入った時刻 (戻るまで)
        self._half_ok = False      # (0.1.28) 二段: この引きで半押しを出してよいと決まった
        self._half_skip = False    # (0.1.28) 二段: 待ちの間に引き切りに入ったので、この引きでは半押しを出さない
        self._tap_until = 0.0      # (0.1.28) 二段: 待ちの間に戻したときの短い半押しの終わりの時刻
        self.half_on = False       # (0.1.26) 半押しが成り立っているか
        self.full_on = False       # (0.1.26) 引き切りが成り立っているか (ロックありなら half_on と同時には立たない)
        self.n_fired = 0           # 操作が成り立った回数 (調べる用)

    def update(self, value, half_assigned, full_assigned, thresholds=None, mode='lock', now=None,
               half_delay=None, tap_hold=None):
        """value = トリガーの値 0〜1。half_assigned / full_assigned = その操作に割り当てがあるか。fired を返す。
        thresholds = (半押し, 引き切り, 解除)。None なら TRIGGER_HALF / TRIGGER_FULL / TRIGGER_RELEASE (0.1.25: プロファイルで変えられる)。
        mode = 'lock' / 'both' / 'switch' (0.1.28。上の説明)。now = 今の時刻 [秒] (None なら time.time())。
        half_delay / tap_hold = 二段の待ちと短い半押しの時間 (None なら TRIGGER_HALF_DELAY_SEC / TRIGGER_TAP_HOLD_SEC)。"""
        half, full, release = thresholds if thresholds else (TRIGGER_HALF, TRIGGER_FULL, TRIGGER_RELEASE)
        v = float(value)
        self.value = v
        if v <= release:
            self.half_zone = False
            self.full_zone = False
        else:
            if v >= half:
                self.half_zone = True
            if v >= full:
                self.full_zone = True
        if mode != 'lock':
            # 二段: 引き切りは区間にいる間だけ。半押しは待ってから (上の説明)。戻った更新では区間が両方外れている
            now = time.time() if now is None else now
            half_delay = TRIGGER_HALF_DELAY_SEC if half_delay is None else half_delay
            tap_hold = TRIGGER_TAP_HOLD_SEC if tap_hold is None else tap_hold
            full_on = bool(full_assigned and self.full_zone)
            if half_assigned and self.half_zone:
                if self._half_since is None:
                    self._half_since = now
                if full_on and not self._half_ok:
                    self._half_skip = True             # 待ちの間に引き切った: この引きでは半押しを出さない
                if not self._half_ok and not self._half_skip and now - self._half_since >= half_delay:
                    self._half_ok = True
            elif not self.half_zone:
                if (half_assigned and self._half_since is not None and not self._half_ok and not self._half_skip
                        and tap_hold > 0):
                    self._tap_until = now + tap_hold   # 待ちの間に戻した: 短く半押しを出す
                self._half_since = None
                self._half_ok = False
                self._half_skip = False
            half_on = bool(half_assigned and ((self._half_ok and self.half_zone and not (mode == 'switch' and full_on))
                                              or now < self._tap_until))
            self.n_fired += int(half_on and not self.half_on) + int(full_on and not self.full_on)
            self.half_on, self.full_on = half_on, full_on
            self.fired = 'full' if full_on else ('half' if half_on else None)
            return self.fired
        if self.fired is not None:
            if v <= release:
                self.fired = None          # ロックを外す。新しい操作は次の更新から
            self.half_on = self.fired == 'half'
            self.full_on = self.fired == 'full'
            return self.fired
        if half_assigned and self.half_zone:
            self.fired = 'half'
            self.n_fired += 1
        elif full_assigned and self.full_zone:
            self.fired = 'full'
            self.n_fired += 1
        self.half_on = self.fired == 'half'
        self.full_on = self.fired == 'full'
        return self.fired

    def zone_key(self):
        """(0.1.26) HUD の段用: 'none' / 'half' / 'full'。"""
        return 'full' if self.full_zone else ('half' if self.half_zone else 'none')

    def zone_text(self):
        if self.full_zone:
            return '引き切り'
        if self.half_zone:
            return '半押し'
        return '戻り'


# --- (0.1.47) キーボードへの出力 (命令 'key') -----------------------------------------------------------------
# ゲームによっては、HOTAS (vJoy) に割り当てられない操作がキーボードにだけある (AC8 の武器の直接選択、ユーザーの試験 2026-11-26)。
# そのため、パネルの項目や割り当てから、キーボードのキーを押せるようにした。Windows の SendInput に、仮想キーでなくスキャンコードで送る。
# 押しているキーは KeyboardOut が数えていて、同じキーを 2 か所から押しても、両方が離すまで離さない。release_all で全部離す。
KEY_SCANCODES = {   # [CONFIG] (0.1.47) キーの名前 → (スキャンコード, 拡張キーか)。名前は大文字・小文字を区別しない
    'ESC': (0x01, False), '1': (0x02, False), '2': (0x03, False), '3': (0x04, False), '4': (0x05, False),
    '5': (0x06, False), '6': (0x07, False), '7': (0x08, False), '8': (0x09, False), '9': (0x0A, False), '0': (0x0B, False),
    'MINUS': (0x0C, False), 'EQUALS': (0x0D, False), 'BACKSPACE': (0x0E, False), 'TAB': (0x0F, False),
    'Q': (0x10, False), 'W': (0x11, False), 'E': (0x12, False), 'R': (0x13, False), 'T': (0x14, False), 'Y': (0x15, False),
    'U': (0x16, False), 'I': (0x17, False), 'O': (0x18, False), 'P': (0x19, False), 'LBRACKET': (0x1A, False), 'RBRACKET': (0x1B, False),
    'ENTER': (0x1C, False), 'LCTRL': (0x1D, False), 'A': (0x1E, False), 'S': (0x1F, False), 'D': (0x20, False), 'F': (0x21, False),
    'G': (0x22, False), 'H': (0x23, False), 'J': (0x24, False), 'K': (0x25, False), 'L': (0x26, False), 'SEMICOLON': (0x27, False),
    'APOSTROPHE': (0x28, False), 'GRAVE': (0x29, False), 'LSHIFT': (0x2A, False), 'BACKSLASH': (0x2B, False),
    'Z': (0x2C, False), 'X': (0x2D, False), 'C': (0x2E, False), 'V': (0x2F, False), 'B': (0x30, False), 'N': (0x31, False),
    'M': (0x32, False), 'COMMA': (0x33, False), 'PERIOD': (0x34, False), 'SLASH': (0x35, False), 'RSHIFT': (0x36, False),
    'NUMPAD_MULTIPLY': (0x37, False), 'LALT': (0x38, False), 'SPACE': (0x39, False), 'CAPSLOCK': (0x3A, False),
    'F1': (0x3B, False), 'F2': (0x3C, False), 'F3': (0x3D, False), 'F4': (0x3E, False), 'F5': (0x3F, False), 'F6': (0x40, False),
    'F7': (0x41, False), 'F8': (0x42, False), 'F9': (0x43, False), 'F10': (0x44, False), 'F11': (0x57, False), 'F12': (0x58, False),
    'NUMPAD7': (0x47, False), 'NUMPAD8': (0x48, False), 'NUMPAD9': (0x49, False), 'NUMPAD_MINUS': (0x4A, False),
    'NUMPAD4': (0x4B, False), 'NUMPAD5': (0x4C, False), 'NUMPAD6': (0x4D, False), 'NUMPAD_PLUS': (0x4E, False),
    'NUMPAD1': (0x4F, False), 'NUMPAD2': (0x50, False), 'NUMPAD3': (0x51, False), 'NUMPAD0': (0x52, False), 'NUMPAD_PERIOD': (0x53, False),
    'NUMPAD_ENTER': (0x1C, True), 'RCTRL': (0x1D, True), 'NUMPAD_DIVIDE': (0x35, True), 'RALT': (0x38, True),
    'HOME': (0x47, True), 'UP': (0x48, True), 'PGUP': (0x49, True), 'LEFT': (0x4B, True), 'RIGHT': (0x4D, True),
    'END': (0x4F, True), 'DOWN': (0x50, True), 'PGDN': (0x51, True), 'INSERT': (0x52, True), 'DELETE': (0x53, True),
}


def key_scancode(name):
    """(0.1.47) キーの名前 → (スキャンコード, 拡張キーか)。'sc:0x1E' / 'sc:0xE048' (E0 = 拡張) の形も書ける。知らない名前は None。"""
    s = str(name).strip().upper()
    if s.startswith('SC:'):
        try:
            v = int(s[3:], 0)
        except ValueError:
            return None
        if 0 < v <= 0xFF:
            return (v, False)
        if 0xE000 < v <= 0xE0FF:
            return (v & 0xFF, True)
        return None
    return KEY_SCANCODES.get(s)


class KeyboardOut(object):
    """(0.1.47) キーボードのキーを押す / 離す (Windows の SendInput、スキャンコード)。Windows 以外では何もしない (警告を 1 回)。"""

    def __init__(self):
        self._held = {}            # (スキャンコード, 拡張) → 押している数
        self._send = None
        self._warned = False
        try:
            import ctypes
            from ctypes import wintypes
            ULONG_PTR = ctypes.c_size_t

            class KEYBDINPUT(ctypes.Structure):
                _fields_ = [('wVk', wintypes.WORD), ('wScan', wintypes.WORD), ('dwFlags', wintypes.DWORD),
                            ('time', wintypes.DWORD), ('dwExtraInfo', ULONG_PTR)]

            class MOUSEINPUT(ctypes.Structure):       # 共用体の大きさを合わせるためだけ (いちばん大きい)
                _fields_ = [('dx', wintypes.LONG), ('dy', wintypes.LONG), ('mouseData', wintypes.DWORD),
                            ('dwFlags', wintypes.DWORD), ('time', wintypes.DWORD), ('dwExtraInfo', ULONG_PTR)]

            class _U(ctypes.Union):
                _fields_ = [('ki', KEYBDINPUT), ('mi', MOUSEINPUT)]

            class INPUT(ctypes.Structure):
                _fields_ = [('type', wintypes.DWORD), ('u', _U)]

            user32 = ctypes.windll.user32
            self._ctypes, self._INPUT, self._KEYBDINPUT, self._user32 = ctypes, INPUT, KEYBDINPUT, user32
            self._send = user32.SendInput
        except Exception as e:
            self._why = str(e)

    def _post(self, code, ext, down):
        if self._send is None:
            if not self._warned:
                self._warned = True
                print("[Key] Warning: キーボードへ出せません (Windows の SendInput が使えない: {})".format(getattr(self, '_why', '?')))
            return False
        flags = 0x0008 | (0x0001 if ext else 0) | (0 if down else 0x0002)   # SCANCODE | EXTENDEDKEY | KEYUP
        try:
            inp = self._INPUT(type=1)                   # INPUT_KEYBOARD
            inp.u.ki = self._KEYBDINPUT(0, code, flags, 0, 0)
            n = self._send(1, self._ctypes.byref(inp), self._ctypes.sizeof(inp))
            if n != 1 and not self._warned:
                self._warned = True
                print("[Key] Warning: SendInput が 0 を返しました (別のアプリに止められたかもしれない)")
            return n == 1
        except Exception as e:
            if not self._warned:
                self._warned = True
                print("[Key] Warning: キーを送れません: {}".format(e))
            return False

    def set(self, sc, down):
        """sc = key_scancode() の結果。押している数を数えて、0 → 1 で押し、1 → 0 で離す。"""
        n = self._held.get(sc, 0)
        if down:
            self._held[sc] = n + 1
            if n == 0:
                self._post(sc[0], sc[1], True)
        elif n > 0:
            if n == 1:
                del self._held[sc]
                self._post(sc[0], sc[1], False)
            else:
                self._held[sc] = n - 1

    def release_all(self):
        for sc in list(self._held):
            self._post(sc[0], sc[1], False)
        self._held = {}


KEYBOARD_OUT = KeyboardOut()


def key_args_names(args):
    """(0.1.47) 命令 'key' の args から、キーの名前の一覧 (押す順) を返す。"""
    if isinstance(args.get('keys'), list):
        return [str(k) for k in args['keys']]
    if 'key' in args:
        return [str(args['key'])]
    return []


_ZONE_BUTTONS = {'left': [4, 5, 6, 7, 8], 'right': [12, 13, 14, 15, 16]}   # VirtualPad の区画ボタン (unpressed_*_trackpad と同じ)


class InputLayer(object):
    """生の入力 → 名前つきの入力 → 割り当て → 命令 → バス (上の説明を参照)。owner は Joystick (config と区画の計算に使う)。"""
    COMMANDS = ['vjoy_button', 'vjoy_zone_button', 'vjoy_axis', 'vjoy_dpad', 'panel_execute', 'key', 'view']   # 命令の一覧 (中身は _cmd_<名前>。0.1.47: 'key'、'view')

    def __init__(self, owner, bus, bindings=None, profile=None):
        """bindings = 割り当ての一覧 (無ければ profile、それも無ければコードの既定)。profile = load_input_profile() の結果か None。"""
        self.owner = owner
        self.bus = bus
        self.profile_name = profile['name'] if profile else '(コードの既定)'
        self.profile_path = profile['path'] if profile else None
        settings = (profile or {}).get('settings') or {}
        self.settings = dict(settings)                              # 0.1.42: DriveAssist も読む
        self.settings_base = dict((profile or {}).get('settings_base') or settings)   # 0.1.43: users/ の上書き前 (既定に戻す用)
        self.config_mode = False          # 0.1.43: True の間 (コンフィグモード) は、割り当ての命令を呼ばない (ゲームへ出さない)
        self.panel_frozen = False         # 0.1.43: True の間 (両スティックを上に倒している) は、パネルを選ばず実行もしない
        self.thresholds = self._read_thresholds(settings)          # (半押し, 引き切り, 解除)
        self.trigger_button_from = settings.get('input.trigger_button_from', TRIGGER_BUTTON_FROM)
        self.trigger_mode = settings.get('input.trigger_mode', TRIGGER_MODE)                    # 0.1.28
        if self.trigger_mode not in TRIGGER_MODES:
            print("[Input] Warning: 'input.trigger_mode' は {} のどれか (今の値 {!r})。'lock' を使います".format(
                ' / '.join(TRIGGER_MODES), self.trigger_mode))
            self.trigger_mode = 'lock'
        self.trigger_lock = self.trigger_mode == 'lock'
        try:
            self.trigger_half_delay = max(0.0, float(settings.get('input.trigger_half_delay', TRIGGER_HALF_DELAY_SEC)))
        except Exception:
            print("[Input] Warning: 'input.trigger_half_delay' を読めません。{} を使います".format(TRIGGER_HALF_DELAY_SEC))
            self.trigger_half_delay = TRIGGER_HALF_DELAY_SEC
        self.trigger_haptic = self._read_bool(settings, 'input.trigger_haptic', TRIGGER_HAPTIC)  # 0.1.26
        self.panels = build_panel_states(profile)   # 0.1.29: 左右のパネルの今の階層 (画面にはまだ出さない)
        for side_name in sorted(self.panels.keys()):
            ps = self.panels[side_name]
            print("[Panel] {}: ルート '{}'、フォルダ {}".format(side_name, ps.root, ', '.join(sorted(ps.folders.keys()))))
        if bindings is None and profile:
            bindings = profile['bindings']
        if bindings is None:
            bindings = default_input_bindings(self.trigger_button_from)
        self.values = {}                  # 名前つきの入力 -> 今の値
        self._button_names = dict(RAW_BUTTON_NAMES)
        self._bind = {}                   # 入力の名前 -> [(命令, 引数), ...]
        self.n_events = 0                 # 名前つきの入力が変わった回数 (bus_status 用)
        self.triggers = {'left': TriggerState(), 'right': TriggerState()}   # 0.1.23: トリガーの状態機械
        self.trigger_test = 0             # 0.1.23: 確かめ用の仮の割り当て 0 = なし / 1 = 引き切りだけ / 2 = 半押しと引き切り
        for name, cmd, args in bindings:
            if cmd not in self.COMMANDS:
                print("[Input] Warning: 知らない命令 '{}' (入力 '{}')。この割り当ては使いません".format(cmd, name))
                continue
            if not self.known_input(name):
                print("[Input] Warning: 知らない入力の名前 '{}' (書き間違い?)。割り当ては残しますが、届かないかもしれません".format(name))
            self._bind.setdefault(name, []).append((cmd, dict(args)))

    @staticmethod
    def _read_bool(settings, key, default):
        """(0.1.26) settings の true / false を読む。それ以外の値なら警告して default。"""
        v = settings.get(key, default)
        if isinstance(v, bool):
            return v
        print("[Input] Warning: '{}' は true か false で書いてください (今の値 {!r})。{} を使います".format(key, v, default))
        return bool(default)

    @staticmethod
    def _read_thresholds(settings):
        """(0.1.25) settings からトリガーのしきい値を読む。おかしい組み合わせなら [CONFIG] の値に戻す。"""
        try:
            half = float(settings.get('input.trigger_half', TRIGGER_HALF))
            full = float(settings.get('input.trigger_full', TRIGGER_FULL))
            release = float(settings.get('input.trigger_release', TRIGGER_RELEASE))
            if 0.0 <= release < half <= full <= 1.0:
                return (half, full, release)
            print("[Input] Warning: トリガーのしきい値の組み合わせがおかしいので使いません (解除 < 半押し <= 引き切り、0〜1): {} / {} / {}".format(
                half, full, release))
        except Exception as e:
            print("[Input] Warning: トリガーのしきい値を読めません: {}".format(e))
        return (TRIGGER_HALF, TRIGGER_FULL, TRIGGER_RELEASE)

    def known_input(self, name):
        """(0.1.25) 名前つきの入力として知っている名前か (書き間違いの警告用)。"""
        hand, _, rest = name.partition('.')
        if hand not in ('left', 'right'):
            return False
        known = set(n for _, n in RAW_BUTTON_NAMES)
        known.update(['trigger_touch', 'trigger_value', 'trigger_half', 'trigger_full', 'stick_dir', 'pov_mode'])
        if name in INPUT_ALIASES:
            return True                                  # 0.1.45: ABXY の別名
        return rest in known or (rest.startswith('b') and rest[1:].isdigit())

    def release_panel_buttons(self):
        """(0.1.43) パネルの項目で押しているボタンを全部離す (コンフィグに入るとき)。"""
        for due, cmd, name, args, hold, mark in list(getattr(self, '_panel_releases', [])):
            try:
                getattr(self, '_cmd_' + cmd)(name, False, args)
                what = self._panel_what(cmd, args)   # 0.1.48: 3 か所の同じ書き方をまとめた
                print("[Panel] {}: {} を離す (コンフィグへ)".format(name.replace('panel.', '', 1).replace('.', ' ', 1), what))
            except Exception as e:
                print("[Panel] Warning: {} を離せません: {}".format(name, e))
        self._panel_releases = []
        for held in getattr(self, '_hud_mark_held', {}).values():
            held.clear()

    def release_all(self):
        """(0.1.25) 押している入力を全部離す (プロファイルを切り替える前に、ボタンを押したままにしないため)。"""
        for name in sorted(self.values.keys()):
            if self.values[name] is True:
                self.set(name, False)
        KEYBOARD_OUT.release_all()      # 0.1.47: キーボードのキーも離す (押したままにしない)

    # --- 生の入力の入口 (Joystick が wheel.py のイベントと毎フレームの値から呼ぶ) ---
    def button_name(self, hand, button):
        return '{}.{}'.format(hand, self._button_names.get(button, 'b{}'.format(button)))

    def button_event(self, hand, button, pressed):
        if getattr(self.owner, '_button_log', False):        # 0.1.45: ボタンの番号を確かめる
            name = self.button_name(hand, button)
            alias = [k for k, v in INPUT_ALIASES.items() if v == name]
            print("[BTN] {} SteamVR のボタン {} = {}{} {}".format(hand, button, name,
                  ' (' + ', '.join(alias) + ')' if alias else '', '押す' if pressed else '離す'))
        self.set(self.button_name(hand, button), bool(pressed))

    def frame(self, left_ctr, right_ctr):
        self.set('left.trigger_value', float(left_ctr.axis))
        self.set('right.trigger_value', float(right_ctr.axis))
        for hand, ctr in (('left', left_ctr), ('right', right_ctr)):
            self._trigger_frame(hand, float(ctr.axis), ctr)

    def _trigger_frame(self, hand, value, ctr=None):
        """0.1.23: トリガーの状態機械を進め、'<手>.trigger_half' / '<手>.trigger_full' を出す。
        0.1.26: 二段と、成り立ったときの振動 (self.trigger_haptic。ctr はそのコントローラー)。0.1.28: 二段は self.trigger_mode。"""
        n_half = hand + '.trigger_half'
        n_full = hand + '.trigger_full'
        ts = self.triggers[hand]
        old_zone = ts.zone_text()
        was_half, was_full = ts.half_on, ts.full_on
        half_assigned = self._half_assigned(n_half) or self.trigger_test >= 2 or self.config_mode   # 0.1.33 / 0.1.43: コンフィグでは半押しで決定
        ts.update(value, half_assigned, n_full in self._bind or self.trigger_test >= 1, self.thresholds,
                  self.trigger_mode, time.time(), self.trigger_half_delay)
        if self.trigger_test and ts.zone_text() != old_zone:
            print("[TRG] {} 区間 {} → {}  (値 {:.2f})".format(hand, old_zone, ts.zone_text(), value))
        if self.trigger_haptic and ctr is not None and (
                (ts.half_on and not was_half) or (ts.full_on and not was_full and half_assigned)):
            self.owner._haptic_pulse(ctr, TRIGGER_HAPTIC_STRENGTH, TRIGGER_HAPTIC_PULSES, TRIGGER_HAPTIC_INTERVAL_SEC)
        self.set(n_half, ts.half_on)
        self.set(n_full, ts.full_on)

    def update_panel_selection(self, lx, ly, rx, ry, right_enabled=True):
        """(0.1.32) 左右のスティックの倒し方で、各パネルの選ぶスロットを決める。
        倒し量が足りなければ選びを変えない (選んだ項目は残る)。変わったときだけ [Panel] の行を出す。
        (0.1.33) 右パネルは right_enabled (十字キーモードでない) のときだけ動く (01 の 3.1)。
        右の項目で exec が 'trigger' でないもの (既定 'tilt') は、倒した時点で実行する。
        一度中央 (遊びの中) に戻してから同じ向きに倒すと、同じ項目をもう一度実行する。"""
        self._panel_release_due()                    # 0.1.34
        if not self.panels or self.panel_frozen:      # 0.1.43: 出入りの操作の間は選ばない
            return
        if not hasattr(self, '_panel_stick_out'):
            self._panel_stick_out = {}
        threshold = assist_cfg(self.owner, 'panel.tilt_exec', PANEL_TILT_EXEC) == 'threshold'   # 0.1.54: プロファイル / コンフィグで変えられる
        p_dead = float(assist_cfg(self.owner, 'panel.stick_deadzone', PANEL_STICK_DEADZONE))      # 0.1.55
        p_release = min(float(assist_cfg(self.owner, 'panel.stick_release', PANEL_STICK_RELEASE)), p_dead)
        for side, x, y, on in (('left_game', lx, ly, True), ('right_game', rx, ry, right_enabled)):
            ps = self.panels.get(side)
            if ps is None:
                continue
            dz = p_release if self._panel_stick_out.get(side) else p_dead   # 0.1.35 (0.1.55: 設定で変えられる)
            slot = panel_slot_from_stick(x, y, ps.slot_count(), dz) if on else None
            if slot is not None and not ps.selectable(slot):
                slot = None if not self._panel_stick_out.get(side) else ps.selected   # NONE は選べない (選びはそのまま)
                if slot is None:
                    continue
            if slot is None:
                if self._panel_stick_out.get(side) and ps.selected is not None and not self._panel_latches(ps):
                    back = ps.latched if (ps.latched is not None and ps.selectable(ps.latched)) else None
                    ps.select(back or '0')                # 0.1.43: latch: false の項目は、戻すと選びが消える (前の項目へ)
                    print("[Panel] {}: 中央に戻したので選びを {} に戻す".format(side, back or '-'))
                self._panel_stick_out[side] = False
                continue
            was_out = self._panel_stick_out.get(side)
            if was_out and slot == ps.selected:
                continue
            self._panel_stick_out[side] = True
            if slot != ps.selected:
                ps.select(slot)
                print("[Panel] {}: 選ぶ {}".format(side, slot))
                if self._panel_latches(ps):
                    ps.latched = slot                # 0.1.43: 戻り先として覚える
            if not was_out:
                self._panel_tilted(side, slot)       # 0.1.42: 中央から倒した瞬間 (クルーズの 2 回倒し)
            if side == 'right_game' and not threshold and not self._panel_waits_trigger(side):
                self._panel_run(side, 'tilt')
        if threshold:
            self._panel_tilt_threshold('right_game', rx, ry, right_enabled)   # 0.1.53
        self._panel_release_due()                    # 0.1.41: 中央に戻したフレームで、押しっぱなしの項目を離す

    def _panel_tilt_threshold(self, side, x, y, on):
        """(0.1.53) 右パネルの倒し実行 PANEL_TILT_EXEC = 'threshold' (決定 B、連絡箱 #154/006)。選びを決めた後に毎フレーム呼ぶ。
        倒し量が T (PANEL_TILT_EXEC_MIN) を越えた瞬間に、選んでいる項目を実行して装填を外す。
        T - PANEL_TILT_REARM_MARGIN を下回ったら「中心扱い」で再装填する (中央まで戻さなくてよい)。T と T - 幅 の間では何も変えない (自崩れ対策)。
        装填が外れたまま隣の項目へ滑り込んだときは、PANEL_TILT_SLIDE_EXEC が True のときだけ実行する。"""
        if not hasattr(self, '_panel_tilt_arm'):
            self._panel_tilt_arm = {}                # side -> [装填済みか, 最後に実行したスロット]
        st = self._panel_tilt_arm.setdefault(side, [True, None])
        ps = (self.panels or {}).get(side)
        mag = math.hypot(x, y) if on else 0.0
        t_min = float(assist_cfg(self.owner, 'panel.tilt_exec_min', PANEL_TILT_EXEC_MIN))     # 0.1.54
        margin = float(assist_cfg(self.owner, 'panel.rearm_margin', PANEL_TILT_REARM_MARGIN))
        slide = bool(assist_cfg(self.owner, 'panel.slide_exec', PANEL_TILT_SLIDE_EXEC))
        if ps is None or mag < t_min - margin:
            if not st[0]:
                print("[Panel] {}: 再装填 (倒し量 {:.2f})".format(side, mag))
            st[0], st[1] = True, None
            return
        if ps.selected is None:
            return
        if not st[0]:
            changed = ps.selected != st[1]           # 装填が外れている: 滑り込み (選びが変わった) のときだけ実行
            st[1] = ps.selected                      # 0.1.59: 実行しない項目 (GEAR など) を通っても「前の項目」を更新する
            if not (slide and changed):
                return                               #   0.1.58: ここでは T 以上を待たない (T − 幅 より外にいれば実行)
            if self._panel_waits_trigger(side) or panel_slot_from_stick(x, y, ps.slot_count(), 0.0) != ps.selected:
                return
            self._panel_run(side, 'tilt')
            return
        if mag < t_min or self._panel_waits_trigger(side):
            return                                   # 装填済み: T を越えた瞬間に実行
        if panel_slot_from_stick(x, y, ps.slot_count(), 0.0) != ps.selected:
            return                                   # スティックの向きの項目が選べない (NONE など): 実行しない
        st[0], st[1] = False, ps.selected
        self._panel_run(side, 'tilt')

    def _panel_latches(self, ps):
        """(0.1.43) 今選んでいる項目は、スティックを戻しても残るか (項目の "latch"、無ければパネルの "latch"、既定 true)。"""
        row = ps.table().get(ps.selected) if ps.selected is not None else None
        v = row.get('latch', ps.latch) if row else ps.latch
        return v is not False

    def _panel_tilted(self, side, slot):
        """(0.1.42) スティックを中央から倒した瞬間に呼ぶ。トリガーで実行する CRUISE の項目 ('toggle') へ 2 回倒したら、
        標準とセンターのクルーズを切り替える (01 の 3.8)。選ぶために倒した 1 回目も数える。"""
        ps = (self.panels or {}).get(side)
        row = ps.table().get(slot) if ps is not None else None
        if not row or row.get('command') != 'cruise' or not self._panel_waits_trigger(side):
            return
        if str((row.get('args') or {}).get('action', 'toggle')) != 'toggle':
            return
        assist = getattr(self.owner, 'assist', None)
        if assist is None:
            return
        msg = assist.cruise_tilt(time.time(), (side, '/'.join(ps.stack), slot))
        if msg:
            print("[Cruise] {} (スティックを 2 回倒した)".format(msg))

    def panel_brake_item(self):
        """(0.1.42) ブレーキの項目 ("command": "brake") を選んでいるパネルの (側, 項目)。無ければ (None, None)。
        選んでいる間だけ、DriveAssist がその側のトリガーのアナログ値を読む (生の値を読むのはこの項目だけ、01 の 3.6・3.7)。"""
        for side in ('left_game', 'right_game'):
            ps = (self.panels or {}).get(side)
            if ps is None or ps.selected is None or ps.slot_kind(ps.selected) != 'item':
                continue
            row = ps.table().get(ps.selected)
            if row is not None and row.get('command') == 'brake':
                return side, row
        return None, None

    def hud_mark(self, mark, now=None):
        """(0.1.42) "hud": mark の項目のボタンを押しているか (離してから HUD_MNVR_HOLD_SEC / HUD_BRAKE_HOLD_SEC の間も True)。"""
        if getattr(self, '_hud_mark_held', {}).get(mark):
            return True
        return (time.time() if now is None else now) < getattr(self, '_hud_mark_until', {}).get(mark, 0.0)

    def drop_axis_bindings(self, axes, why):
        """(0.1.42) 'vjoy_axis' の割り当てのうち、軸 axes ('HID_USAGE_SL0' など) に出すものを外す (同じ軸を 2 つが書くと揺れるため)。"""
        dropped = []
        for name in sorted(self._bind.keys()):
            keep = [(c, a) for c, a in self._bind[name] if not (c == 'vjoy_axis' and a.get('axis') in axes)]
            if len(keep) != len(self._bind[name]):
                dropped.append(name)
                self._bind[name] = keep
        if dropped:
            print("[Input] {}: {} の元の割り当てを外しました ({})".format(why, ' / '.join(a.replace('HID_USAGE_', '') for a in axes),
                                                              ', '.join(dropped)))
        return dropped

    def _panel_waits_trigger(self, side):
        """(0.1.33) そのパネルで今、トリガーで実行する項目を選んでいるか。
        左は項目を選んでいればいつも (左 GAME パネルは全部トリガーで実行)。右は項目の exec が 'trigger' のときだけ。
        下の階層の 1 (戻る) と REST も、左ではトリガー待ち。"""
        ps = (self.panels or {}).get(side)
        if ps is None or ps.selected is None:
            return False
        kind = ps.slot_kind(ps.selected)
        if kind in ('error_none', 'none'):
            return False
        if side == 'left_game':
            return True                      # 左 GAME パネルは、戻る・REST・フォルダも全部トリガー
        row = ps.table().get(ps.selected) or {}
        if side == 'left_game':
            return True
        return row.get('exec', 'tilt') == 'trigger'

    def _a_blocked(self, name, value):
        """(0.1.35) A ボタンを封じるか。そのパネルの側 (right.a = 右パネル、left.a = 左パネル) で、
        "block_a": true の項目を選んでいる間に押した A は、ゲームへ出さない。押したときに封じた A は、離すときも出さない。"""
        if not hasattr(self, '_a_held_blocked'):
            self._a_held_blocked = set()
        if not value:
            if name in self._a_held_blocked:
                self._a_held_blocked.discard(name)
                return True
            return False
        ps = (self.panels or {}).get('right_game' if name == 'right.a' else 'left_game')
        row = ps.table().get(ps.selected) if (ps is not None and ps.selected is not None) else None
        if row is not None and row.get('block_a') is True:
            self._a_held_blocked.add(name)
            print("[Panel] {}: A を封じました ({} を選んでいる間)".format(name, row.get('label', ps.selected)))
            return True
        return False

    def _half_assigned(self, n_half):
        """(0.1.33) 半押しに割り当てがあるか (トリガーのロック用)。panel_execute だけの割り当ては、そのパネルで
        今トリガーで実行する項目を選んでいるときだけ「ある」とみなす。選んでいなければ、引き切り (GUN など) が出る。"""
        for cmd, args in self._bind.get(n_half, ()):
            if cmd != 'panel_execute' or self._panel_waits_trigger(args.get('panel', 'left_game')):
                return True
        return False

    @staticmethod
    def _panel_what(cmd, args):
        """(0.1.48) [Panel] の行に出す「何を押す / 離すか」の短い文。"""
        if cmd == 'key':
            return 'キーボード ' + '+'.join(key_args_names(args))
        if cmd == 'view':
            return 'VIEW'
        if cmd == 'view_center':
            return 'RX / RY の中央固定'
        return 'vJoy ボタン {}'.format(args.get('button'))

    def _view_double_click(self, side, slot, row, name, how):
        """(0.1.48) VIEW の項目のダブルクリック。項目の実行 (トリガーなら半押し、スティックで実行する項目なら倒し) の 2 回目が
        1 回目から panel.double_click_sec 以内なら、VIEW を止めて項目の "double" (既定 = vJoy ボタン VIEW_DOUBLE_BUTTON) を押す。
        実行した操作を続けている間 (半押し / 倒したまま) は押し続ける (長押しできる)。その間 RX / RY は中央 (_cmd_view_center)。
        ダブルクリックでないとき (1 回目) は None を返す (呼び出し元がいつもの VIEW を実行する)。
        理由: VIEW の機能の前は、この項目でゲームの視点変更のボタンを出していた (ユーザー 2026-11-29)。"""
        dbl = row.get('double')                          # 0.1.51: 項目に無ければ、プロファイルの view.double / _button / _key
        if 'double' not in row:
            c = getattr(getattr(self.owner, 'assist', None), 'cfg', None) or {}
            how_dbl = c.get('view.double', VIEW_DOUBLE)
            if how_dbl == 'key':
                dbl = {'command': 'key', 'args': {'key': c.get('view.double_key', VIEW_DOUBLE_KEY)}}
            elif how_dbl == 'button':
                dbl = {'command': 'vjoy_button', 'args': {'button': int(c.get('view.double_button', VIEW_DOUBLE_BUTTON))}}
        if dbl is None or dbl is False:
            return None                                  # "double": null / false = 使わない (0.1.47 と同じ)
        if not hasattr(self, '_view_last_press'):
            self._view_last_press = {}
        now = time.time()
        assist = getattr(self.owner, 'assist', None)
        sec = assist.cfg['panel.double_click_sec'] if assist is not None else PANEL_DOUBLE_CLICK_SEC
        last = self._view_last_press.get(name)
        if last is None or now - last > sec:
            self._view_last_press[name] = now            # 1 回目: 時刻を覚えて、いつもの VIEW
            return None
        self._view_last_press.pop(name, None)            # 3 回目はまた 1 回目として数える
        dcmd = dbl.get('command') if isinstance(dbl, dict) else None
        dargs = dict(dbl.get('args') or {}) if isinstance(dbl, dict) else {}
        if dcmd not in ('vjoy_button', 'key') or (dcmd == 'vjoy_button' and not isinstance(dargs.get('button'), int)):
            print("[Panel] Warning: {} の {} の double は {{\"command\": \"vjoy_button\", \"args\": {{\"button\": 10}}}} "
                  "か command 'key' の形で書いてください ({!r})。いつもの VIEW にします".format(side, slot, dbl))
            return None
        keep = []
        for e in self._panel_releases:                   # 1 回目の VIEW がまだ続いていれば止める
            if e[1] == 'view' and e[2] == name:
                self._cmd_view(name, False, e[3])
            else:
                keep.append(e)
        self._panel_releases = keep
        dname = name + '.double'
        try:
            getattr(self, '_cmd_' + dcmd)(dname, True, dargs)
        except Exception as e:
            print("[Panel] Warning: {} の {} のダブルクリックを実行できません: {}".format(side, slot, e))
            return 'ダブルクリック: 出せなかった'
        self._cmd_view_center(dname, True, {})
        hold = (how, side, slot)                         # PANEL_ITEM_HOLD によらず長押しできる
        due = now + PANEL_PRESS_SEC
        self._panel_releases.append((due, dcmd, dname, dargs, hold, None))
        self._panel_releases.append((due, 'view_center', dname, {}, hold, None))
        until = 'トリガーを戻すまで' if how == 'trigger' else 'スティックを戻すまで'
        return 'ダブルクリック: VIEW を止めて {} を押す ({}。その間 RX / RY は中央)'.format(self._panel_what(dcmd, dargs), until)

    def _panel_item_press(self, side, slot, row, how='trigger'):
        """(0.1.34) 項目の 'command' と 'args' (割り当てと同じ書き方) を呼ぶ。押して、PANEL_PRESS_SEC 後に離す。
        (0.1.41) 押しっぱなし (PANEL_ITEM_HOLD か項目の "hold") なら、実行した操作が続いている間は離さない:
          how 'trigger' = そのパネルのトリガーの半押しを離すまで / 'tilt' = スティックを中央に戻すか、別の項目に移るまで。
        命令が無い項目は行に出すだけ。書ける命令は PANEL_ITEM_COMMANDS だけ。
        (0.1.42) 'brake' と 'cruise' は DriveAssist へ渡す (ボタンは出さない)。"hud": "mnvr" などの項目は、ボタンを押している間
        HUD の印 ('sig:mnvr') を入れる。返り値 = vJoy へ何を出すかの短い文 (_panel_run が [Panel] の行に足す)。"""
        cmd = row.get('command')
        if cmd is None:
            return 'vJoy へは出さない'
        if cmd not in PANEL_ITEM_COMMANDS:
            print("[Panel] Warning: パネルの項目に書ける命令は {} だけです ({} の {}: {!r})".format(
                ', '.join(PANEL_ITEM_COMMANDS), side, slot, cmd))
            return 'vJoy へは出さない (知らない命令)'
        args = dict(row.get('args') or {})
        assist = getattr(self.owner, 'assist', None)
        if cmd == 'brake':
            return assist.brake_text(args, side) if assist is not None else 'vJoy へは出さない (ブレーキの仕組みが無い)'
        if cmd == 'config':
            self.owner._config_request = True       # 0.1.43: Joystick.update が次のフレームでコンフィグモードに入る
            return 'コンフィグモードへ (vJoy へは出さない)'
        if cmd == 'cruise':
            action = str(args.get('action', 'toggle'))
            if action not in CRUISE_ACTIONS:
                print("[Panel] Warning: クルーズの args の action は {} のどれか ({} の {}: {!r})".format(
                    ' / '.join(CRUISE_ACTIONS), side, slot, action))
                return 'vJoy へは出さない (知らない action)'
            if assist is None:
                return 'vJoy へは出さない (クルーズの仕組みが無い)'
            return assist.cruise_command(action, self.owner.throttle_z.x, time.time())
        name = 'panel.{}.{}'.format(side, slot)
        # (0.1.37) "buttons": [a, b] = 同時押し (MNVR がゲームによっては 2 つのボタンの同時押しなので)
        many = [dict(args, button=b) for b in args['buttons']] if isinstance(args.get('buttons'), list) else [args]
        if not hasattr(self, '_panel_releases'):
            self._panel_releases = []
        if not hasattr(self, '_hud_mark_held'):
            self._hud_mark_held = {}
            self._hud_mark_until = {}
        if cmd == 'view':
            text = self._view_double_click(side, slot, row, name, how)   # 0.1.48: 2 回目ならボタン
            if text is not None:
                return text
        mark = row.get('hud')
        if mark is not None and str(mark).strip().lower() in PANEL_ITEM_HUD_MARKS:
            mark = str(mark).strip().lower()                                      # 0.1.61: 'MNVR' と書いても同じ (VC コンソールは大文字で書く)
        if mark is not None and mark not in PANEL_ITEM_HUD_MARKS:
            ikeys = [d['key'] for d in hud_indicator_defs(self.settings)[0]]     # 0.1.61: 自分で決めた通知の段の名前
            if str(mark).strip().upper() in ikeys:
                mark = 'ind:' + str(mark).strip().upper()
        if mark is not None and mark not in PANEL_ITEM_HUD_MARKS and not str(mark).startswith('ind:'):
            print("[Panel] Warning: 項目の hud は {} のどれか ({} の {}: {!r})。印は出しません".format(
                ' / '.join(PANEL_ITEM_HUD_MARKS), side, slot, mark))
            mark = None
        hold_on = bool(row.get('hold', PANEL_ITEM_HOLD))
        pressed = []
        for a in many:
            try:
                getattr(self, '_cmd_' + cmd)(name, True, a)
            except Exception as e:
                print("[Panel] Warning: {} の {} を実行できません: {}".format(side, slot, e))
                continue
            pressed.append('+'.join(key_args_names(a)) if cmd == 'key' else 'VIEW' if cmd == 'view' else a.get('button'))
            hold = (how, side, slot) if hold_on else None   # 0.1.41
            self._panel_releases.append((time.time() + PANEL_PRESS_SEC, cmd, name, a, hold, mark))
            if mark:
                self._hud_mark_held.setdefault(mark, set()).add((name, a.get('button')))
        if not pressed:
            return 'vJoy へは出せなかった'
        if hold_on:
            until = 'トリガーを戻すまで' if how == 'trigger' else 'スティックを戻すまで'
        else:
            until = '{:.1f} 秒'.format(PANEL_PRESS_SEC)
        if cmd == 'key':
            return 'キーボード {} を押す ({}。vJoy へは出さない)'.format(' + '.join(str(b) for b in pressed), until)   # 0.1.47
        if cmd == 'view':
            return '頭の向きを vJoy の RX / RY に出す ({})'.format(until)   # 0.1.47
        return 'vJoy ボタン {} を押す ({})'.format(' + '.join(str(b) for b in pressed), until)

    def _panel_still_held(self, hold):
        """(0.1.41) 押しっぱなしの項目で、実行した操作がまだ続いているか。"""
        if hold is None:
            return False
        how, side, slot = hold
        if how == 'trigger':
            return bool(getattr(self, '_panel_trigger_on', {}).get(side))
        ps = (self.panels or {}).get(side)
        return bool(getattr(self, '_panel_stick_out', {}).get(side)) and ps is not None and ps.selected == slot

    def _panel_release_due(self):
        """(0.1.34) 押す時間が過ぎた項目のボタンを離す (毎フレーム、update_panel_selection から)。"""
        rel = getattr(self, '_panel_releases', None)
        if not rel:
            return
        now = time.time()
        keep = []
        for due, cmd, name, args, hold, mark in rel:
            if now < due or self._panel_still_held(hold):
                keep.append((due, cmd, name, args, hold, mark))
                continue
            try:
                getattr(self, '_cmd_' + cmd)(name, False, args)
                what = self._panel_what(cmd, args)   # 0.1.48: 3 か所の同じ書き方をまとめた
                print("[Panel] {}: {} を離す".format(name.replace('panel.', '', 1).replace('.', ' ', 1), what))   # 0.1.42
            except Exception as e:
                print("[Panel] Warning: {} を離せません: {}".format(name, e))
            if mark:                                                    # 0.1.42: HUD の印は離してから少し残す
                held = self._hud_mark_held.get(mark, set())
                held.discard((name, args.get('button')))
                if not held:
                    self._hud_mark_until[mark] = now + (HUD_BRAKE_HOLD_SEC if mark == 'brake' else
                                                        0.0 if mark.startswith('ind:') else HUD_MNVR_HOLD_SEC)   # 0.1.61: 通知の段は自分の秒数
        self._panel_releases = keep

    def _panel_run(self, side, how):
        """(0.1.33) パネルで選んでいる項目を実行して、結果を [Panel] の行に出す。how = 'trigger' / 'tilt'。
        (0.1.42) 項目の行の後ろに、vJoy へ何を出すか ('→ vJoy ボタン 23 を押す' など) を書く (_panel_item_press の返り値)。"""
        ps = self.panels[side]
        slot = ps.selected
        kind, what = ps.execute()
        if kind == 'item':
            text = self._panel_item_press(side, slot, what, how)
            print("[Panel] {}: 実行 {} {} ({}) → {}".format(side, slot, what.get('label', what), how, text))
        elif kind == 'enter':
            print("[Panel] {}: {} でフォルダ '{}' に入る (vJoy へは出さない)".format(side, slot, what))
        elif kind == 'back':
            print("[Panel] {}: 戻る (今 '{}'。vJoy へは出さない)".format(side, ps.stack[-1]))
        elif kind == 'rest':
            print("[Panel] {}: REST (何もしない。vJoy へは出さない)".format(side))
        else:
            print("[Panel] {}: 何もしない (選び {})".format(side, slot or '-'))

    def panel_hud_values(self):
        """(0.1.31) HUD の段用: 左右のパネルの今の階層と選んでいるスロット。panels が無ければ None。"""
        if not self.panels:
            return None
        out = {}
        for side, mark in (('left_game', 'L'), ('right_game', 'R')):
            ps = self.panels.get(side)
            out[mark] = '-' if ps is None else '{} sel {}'.format('/'.join(ps.stack), ps.selected or '-')   # HUD のフォントに '>' が無い
        return out

    def trigger_hud_values(self):
        """(0.1.26) HUD の区間の段に渡す値 {'left': (区間, 操作), 'right': ...} と、段を出すか。"""
        out = {}
        for hand in ('left', 'right'):
            ts = self.triggers[hand]
            out[hand] = (ts.zone_key(), ts.fired)
        active = any(ts.value > self.thresholds[2] for ts in self.triggers.values())
        return out, active

    def cycle_trigger_test(self):
        """コマンド 'trigger_test': 仮の割り当てを なし → 引き切りだけ → 半押しと引き切り → なし の順に切り替える。"""
        self.trigger_test = (self.trigger_test + 1) % 3
        text = ['なし (ログも止める)', '引き切りだけ', '半押しと引き切り'][self.trigger_test]
        print("[TRG] 確かめ用の仮の割り当て: {}  (しきい値 半押し {:.2f} / 引き切り {:.2f} / 解除 {:.2f}。仮の割り当てはゲームへ出しません)".format(
            text, self.thresholds[0], self.thresholds[1], self.thresholds[2]))
        if self.trigger_test == 2 and self.trigger_button_from == 'analog' and self.trigger_lock:
            print("[TRG] 注意: 半押しに仮の割り当てがある間は、ロックで引き切りのボタン (1 / 9 番) がゲームへ出ません (GEAR を選んでいる間と同じ)")

    # --- 名前つきの入力 ---
    def set(self, name, value):
        """名前つきの入力の値を変える。変わったときだけ、割り当ての命令を呼ぶ。"""
        if name in self.values and self.values[name] == value:
            return
        self.values[name] = value
        self.n_events += 1
        if self.config_mode:
            return                           # 0.1.43: コンフィグ中は値だけ持つ (ConfigMode が読む)
        if name in ('left.a', 'right.a') and self._a_blocked(name, value):
            return                           # 0.1.35: パネルの項目の block_a
        if self.trigger_test and (name.endswith('.trigger_half') or name.endswith('.trigger_full')):
            print("[TRG] {} {}".format(name, '成り立った' if value else '外れた'))
        for cmd, args in self._bind.get(name, ()):
            getattr(self, '_cmd_' + cmd)(name, value, args)

    # --- 命令 ---
    def _cmd_vjoy_button(self, name, value, args):
        if value:
            need = args.get('press_needs')
            if need and not getattr(self.owner.config, need):
                return
        self.bus.set_button(args['button'], bool(value), 'in:' + name)

    def _cmd_key(self, name, value, args):
        """(0.1.47) 命令 'key': キーボードのキーを押す / 離す (KeyboardOut)。押すときは書いた順、離すときは逆の順。"""
        names = key_args_names(args)
        if not value:
            names = list(reversed(names))
        for k in names:
            sc = key_scancode(k)
            if sc is None:
                print("[Key] Warning: 知らないキーの名前です ({}: {!r})。KEY_SCANCODES の名前か 'sc:0x1E' の形で書く".format(name, k))
                continue
            KEYBOARD_OUT.set(sc, bool(value))

    def _cmd_view(self, name, value, args):
        """(0.1.47) 命令 'view': True の間、頭の向きを RX / RY に出す (Joystick._view_rxry が毎フレーム読む)。"""
        holders = getattr(self.owner, '_view_holders', None)
        if holders is None:
            holders = self.owner._view_holders = set()
        was = bool(holders)
        if value:
            holders.add(name)
        else:
            holders.discard(name)
        if was != bool(holders):
            print("[View] 頭の向きを RX / RY に{}".format('出します' if holders else '出すのをやめました'))

    def _cmd_view_center(self, name, value, args):
        """(0.1.48) 内部用 (割り当てやパネルの command には書けない)。True の間、vJoy の RX / RY を中央 (0.5) にする
        (Joystick._view_rxry が読む)。VIEW のダブルクリックでボタンを押している間に使う。"""
        holders = getattr(self.owner, '_view_center_holders', None)
        if holders is None:
            holders = self.owner._view_center_holders = set()
        if value:
            holders.add(name)
        else:
            holders.discard(name)

    def _cmd_panel_execute(self, name, value, args):
        """(0.1.33) 命令 'panel_execute': 入力が成り立ったとき、args['panel'] のパネルで選んでいる項目を実行する。
        トリガー待ちの項目 (左は全部、右は exec が 'trigger') だけ。それ以外を選んでいるときは何もしない
        (そのときはロックの決まりで、この入力は割り当てが無いとみなされ、引き切りの割り当てが出る)。"""
        side = args.get('panel', 'left_game')
        if not hasattr(self, '_panel_trigger_on'):
            self._panel_trigger_on = {}
        self._panel_trigger_on[side] = bool(value)       # 0.1.41: 押しっぱなしの項目は、これが False になるまで離さない
        if not value or self.panel_frozen:                # 0.1.43: 出入りの操作の間は実行しない (01 の 3.4、R2)
            return
        if side not in (self.panels or {}):
            print("[Panel] {} がプロファイルに無いので実行できません ({})".format(side, name))
            return
        if self._panel_waits_trigger(side):
            self._panel_run(side, 'trigger')

    def _cmd_vjoy_zone_button(self, name, value, args):
        hand = args['hand']
        src = 'in:' + name
        nums = args.get('buttons')                       # 0.1.45: 区画ごとの番号を変える。5 つの番号を、既定の並び (左 4〜8 / 右 12〜16) と同じ順に書く
        if not (isinstance(nums, list) and len(nums) == len(_ZONE_BUTTONS[hand])):
            if nums is not None and not getattr(self, '_zone_warned', False):
                self._zone_warned = True
                print("[Input] Warning: {} の buttons は {} 個の番号で書いてください。既定の番号を使います".format(name, len(_ZONE_BUTTONS[hand])))
            nums = _ZONE_BUTTONS[hand]
        if value:
            zone = self.owner.get_trackpad_zone(right=(hand == 'right'))
            idx = _ZONE_BUTTONS[hand].index(zone) if zone in _ZONE_BUTTONS[hand] else 0
            self.bus.set_button(int(nums[idx]), True, src)
        else:
            for b_id in nums:
                self.bus.set_button(int(b_id), False, src)

    def _cmd_vjoy_axis(self, name, value, args):
        self.bus.set_axis(globals()[args['axis']], int(value * 0x8000))

    def _cmd_vjoy_dpad(self, name, value, args):
        if 'right.stick_dir' not in self.values or 'left.pov_mode' not in self.values:
            return
        pov = bool(self.values['left.pov_mode'])
        direction = self.values['right.stick_dir']
        if not pov and 'right_game' in (self.panels or {}):
            direction = 5     # 0.1.34: 右パネルがある間、十字キーモードでないときのボタンは出さない (パネルの項目が代わり)
        btns = self.settings.get('dpad.buttons', DPAD_BUTTONS)  # 0.1.45: 既定は POV だけ (ボタンは出さない)
        if not (isinstance(btns, list) and len(btns) == 4):
            btns = []
        self.owner._dpad_output(pov, direction, 'in:right.stick_dir', btns, args.get('pov', 1))

    def status_lines(self):
        on = sorted(k for k, v in self.values.items() if v is True)
        lines = ["[Input] 押している入力: {}".format(' '.join(on) if on else 'なし')]
        lines.append("[Input] トリガーの値: 左 {:.3f} / 右 {:.3f}  (入力が変わった回数 {})".format(
            float(self.values.get('left.trigger_value', 0.0)), float(self.values.get('right.trigger_value', 0.0)),
            self.n_events))
        lines.append("[Input] 十字キー: 方向 {} / {}".format(
            self.values.get('right.stick_dir', '-'), 'POV' if self.values.get('left.pov_mode') else 'ボタン'))
        for hand in ('left', 'right'):
            ts = self.triggers[hand]
            lines.append("[Input] トリガー {}: 値 {:.2f} / 区間 {} / 成り立っている操作 {} (成り立った回数 {})".format(
                hand, ts.value, ts.zone_text(), {None: 'なし', 'half': '半押し', 'full': '引き切り'}[ts.fired], ts.n_fired))
        lines.append("[Input] しきい値 半押し {:.2f} / 引き切り {:.2f} / 解除 {:.2f}、確かめ用の割り当て {}".format(
            self.thresholds[0], self.thresholds[1], self.thresholds[2], ['なし', '引き切りだけ', '半押しと引き切り'][self.trigger_test]))
        lines.append("[Input] 半押しと引き切り: {} / 振動 {}".format(
            {'lock': 'ロック (先に成り立った方だけ)', 'both': '二段 (両方)', 'switch': '切り替わる二段 (引き切りで半押しを離す)'}[self.trigger_mode]
            + ('' if self.trigger_lock else '、半押しの待ち {:.2f} 秒'.format(self.trigger_half_delay)),
            'あり' if self.trigger_haptic else 'なし'))
        lines.append("[Input] プロファイル: {} / 割り当て {} 行".format(
            self.profile_name, sum(len(v) for v in self._bind.values())))
        return lines


# ==============================================================================
# ブレーキとクルーズ DriveAssist  (0.1.42)
# ==============================================================================
# ■ 決まり (正本は非公開の作業メモの「01 の 3.7 スロットル A/B モード、ブレーキ」と「3.8 クルーズ」。ここはそれをコードにしたもの)
#   - ブレーキ: パネルの項目 "command": "brake" を選んでいる間だけ、そのパネルの側のトリガーのアナログ値 ('<手>.trigger_value') を読む
#     (左パネル = 左トリガー)。生の値を読む命令はブレーキの項目にだけあるので、他の項目でトリガーを引いてもブレーキにならない (3.6)。
#     BRAKE の項目をトリガーで「実行」してもボタンは出さない (項目の実行 = アナログブレーキ、Q26 の R4)。ログに 1 行出すだけ。
#     計算: トリガーの値 → brake.start〜brake.full を 0〜1 に → brake.curve 乗 → brake.smooth_sec でなめらかに → brake.max 倍。
#     方式 brake.method (A モード): 'pseudo' = スロットルの出力から引く (0 未満にしない。ゲームにブレーキが無いとき) /
#       'axis' = brake.axis の軸に出す (その軸の元の割り当ては外す) / 'button' = 量が brake.button_on 以上で brake.button を押す
#       (離すのはその 8 割未満。ばたつき防止)。B モードでは方式によらず SL1 に出す。
#   - クルーズ: "command": "cruise"、"args": {"action": ...}
#       'toggle' (既定) 選んだだけでは何もしない。トリガーのダブルクリック (panel.double_click_sec 以内に 2 回半押し。0.1.47 までは cruise.double_click_sec) で入る / 切る (Q13)。
#                その項目へスティックを 2 回倒す (cruise.double_tilt_sec 以内) と、標準とセンターを切り替える。選ぶために倒した 1 回目も数える。
#       'on' / 'off' / 'center'  1 回のトリガーで入る / 切る / 標準とセンターを切り替える (確かめ用。メニューにも使える)。
#     入ったとき: 標準 = そのときのスロットルの値を保つ / センター = 50% (HUD は CRUISE C)。CRUISE_MODE_Power が数値ならその値。
#     (0.1.43) クルーズの間にスロットルをつかむと、つかんだ瞬間にレバーをクルーズの値に合わせ、つかんでいる間はレバーの値を出す
#     (cruise.adjust = 'temporary': 離すとクルーズの値に戻る / 'set': 離したところが新しいクルーズの値 / 'locked': 0.1.42 と同じく変わらない)。
#     cruise.exit_on_move が数値なら、つかんだスロットルをつかんだときからそれ以上動かすと切れる。
#     切ったとき、スロットルはクルーズの値から続く (Joystick がつかみ直しの基準を合わせるので跳ばない)。
#     クルーズ中はスロットルのリミッターを止める。プロファイルを切り替えるとクルーズは切れる (DriveAssist を作り直す)。
#   - スロットルの出し方 throttle.mode:
#       'A' (既定) スロットル = RZ (今まで通り)。
#       'B' ゲームパッド向け (AC8 の互換モードなど)。throttle.b_center_neutral = true (既定) なら、レバーの 50% より前 = アクセル (SL0)、
#           後ろ = ブレーキ (SL1)。ブレーキの項目の量と比べて大きい方を SL1 に出す (両方同時に入ることもある。AC8 のハイ G ターン)。
#           false なら SL0 = レバーの値そのまま、SL1 = ブレーキの項目の量。RZ にも今まで通りスロットルを出す (使わないゲームは割り当てない)。
#           SL0 / SL1 に出していた元のトリガーの軸の割り当て ('vjoy_axis') は外す (同じ軸を 2 つが書くと揺れるため)。
#   - 設定はプロファイルの settings (下の DRIVE_ASSIST_SETTINGS の名前) が優先、無ければ [CONFIG]。ブレーキの項目の args に
#     'brake.' を除いた名前 (例 {"method": "axis", "max": 0.6}) を書くと、その項目だけ変わる。おかしい値は警告して [CONFIG] の値。
#   - vJoy へは書かない。書くのは Joystick._drive_frame (throttle_outputs() の結果を書く)。HUD の値も Joystick が渡す。
THROTTLE_MODE = 'A'                        # [CONFIG] (0.1.42) スロットルの出し方 'A' (RZ) / 'B' (アクセル SL0 + ブレーキ SL1)。'throttle.mode' が優先
THROTTLE_B_CENTER_NEUTRAL = True           # [CONFIG] (0.1.42) B モードで、レバーの真ん中をニュートラルにする (前 = アクセル、後ろ = ブレーキ)。'throttle.b_center_neutral'
BRAKE_METHOD = 'pseudo'                    # [CONFIG] (0.1.42) ブレーキの方式 'pseudo' / 'axis' / 'button' (A モード)。'brake.method'
BRAKE_MAX = 1.0                            # [CONFIG] (0.1.42) 効きの最大値 0〜1 (疑似ブレーキならスロットルから引く最大の量)。'brake.max'
BRAKE_CURVE = 1.0                          # [CONFIG] (0.1.42) 引き具合の曲がり方 (1 = まっすぐ、2 = 引き始めがゆるい、0.5 = 引き始めから強い)。'brake.curve'
BRAKE_SMOOTH_SEC = 0.08                    # [CONFIG] (0.1.42) トリガーにブレーキが追いつくまでの時間 [秒] (0 = すぐ。大きいほどなめらか)。'brake.smooth_sec'
BRAKE_START = 0.10                         # [CONFIG] (0.1.42) ブレーキが効き始めるトリガーの値 (TRIGGER_RELEASE と同じにしてある)。'brake.start'
BRAKE_FULL = 0.95                          # [CONFIG] (0.1.42) ブレーキが最大になるトリガーの値。'brake.full'
BRAKE_AXIS = 'HID_USAGE_SL1'               # [CONFIG] (0.1.42) 'axis' のときの軸 (BRAKE_AXES のどれか)。'brake.axis'
BRAKE_BUTTON = 28                          # [CONFIG] (0.1.42) 'button' のときの vJoy ボタン (仮の番号)。'brake.button'
BRAKE_BUTTON_ON = 0.5                      # [CONFIG] (0.1.42) 'button' のとき、ボタンを押すブレーキの量 (0〜1)。'brake.button_on'
PANEL_DOUBLE_CLICK_SEC = 0.40              # [CONFIG] (0.1.42) トリガーの 2 回の半押しの間がこれ以内ならダブルクリック [秒]。クルーズと VIEW (0.1.48) で使う。
                                           #   'panel.double_click_sec' (0.1.48 で cruise.double_click_sec から改名。古い名前も読む)
CRUISE_DOUBLE_TILT_SEC = 0.60              # [CONFIG] (0.1.42) スティックの 2 回の倒しの間がこれ以内なら、標準 / センターを切り替える [秒]。'cruise.double_tilt_sec'
CRUISE_EXIT_ON_MOVE = None                 # [CONFIG] (0.1.42) None = ダブルクリックだけで切れる。数値 (0〜1) = つかんだスロットルをこれ以上動かしたら切れる。'cruise.exit_on_move'
# (0.1.45) アンチデッドゾーン: ゲーム側に変えられないデッドゾーン (AC7・AC8 は約 20%) があるとき、出力を 0 から始めずこの値から始めて打ち消す。
#   0.20 ≒ Steam のコントローラー設定のアンチデッドゾーン 6500 (32767 を 100% とした値)。中央のある軸は左右 (前後) それぞれに、
#   スロットルは 0 からの片側にかける。軸ごとに別々 (Steam の「四角」と同じ考え方)。0 = かけない (0.1.44 までと同じ)。
#   STICK_ADZ_BUFFER より小さい入力は 0 のまま (手のぶれでふらつかないように)。アンチデッドゾーンが 0 の軸には、この幅もかけない。
STICK_ANTI_DEADZONE_X = 0.0                # [CONFIG] (0.1.45) 操縦桿の左右 (ロール、vJoy X)。'stick.anti_deadzone_x'
STICK_ANTI_DEADZONE_Y = 0.0                # [CONFIG] (0.1.45) 操縦桿の前後 (ピッチ、vJoy Y)。'stick.anti_deadzone_y'
STICK_ANTI_DEADZONE_Z = 0.0                # [CONFIG] (0.1.45) 操縦桿のひねり (ヨー、vJoy Z)。'stick.anti_deadzone_z'
THROTTLE_ANTI_DEADZONE = 0.0               # [CONFIG] (0.1.45) スロットル (vJoy RZ、B モードのアクセル SL0)。'throttle.anti_deadzone'
STICK_ADZ_BUFFER = 0.02                    # [CONFIG] (0.1.45) これより小さい入力は 0 のまま (0〜0.2)。'stick.adz_buffer'
# (0.1.47) デッドゾーン: こちら側で、中央付近の小さな倒し (ひねり) を 0 にする。残りは 0 から 1 に引き伸ばす (端の値は変わらない)。
#   アンチデッドゾーンとは逆の働き。AC8 で MOD を入れないとヨーがすぐ入ってしまったため (ユーザーの試験 2026-11-26)。
#   アンチデッドゾーンと両方かけたときは、先にデッドゾーン、そのあとアンチデッドゾーン。カーブはかけない (ユーザー: 今は要らない)。
STICK_DEADZONE_X = 0.0                     # [CONFIG] (0.1.47) 操縦桿の左右 (ロール、vJoy X)。0〜0.5。'stick.deadzone_x'
STICK_DEADZONE_Y = 0.0                     # [CONFIG] (0.1.47) 操縦桿の前後 (ピッチ、vJoy Y)。'stick.deadzone_y'
STICK_DEADZONE_Z = 0.0                     # [CONFIG] (0.1.47) 操縦桿のひねり (ヨー、vJoy Z)。'stick.deadzone_z'
# (0.1.49) 出力ランプ: Steam の入力の設定の「出力ランプ」の最小値 / 最大値にならう (ロールとピッチだけ。ユーザーの指示 2026-11-29)。
#   最小値 = 中央からこの量までの倒しは 0 (ドリフト対策。記事のおすすめは 3〜8%)。最大値 = この量まで倒すと出力が端 (倒す距離を短くする)。
#   間はまっすぐ引き伸ばす。デッドゾーンのあと、アンチデッドゾーンの前にかける。軸ごとに別々 (他の軸の倒し方によらない)。
STICK_RAMP_MIN_X = 0.0                     # [CONFIG] (0.1.49) ロール (vJoy X) の出力ランプの最小値 0〜0.5。'stick.ramp_min_x'
STICK_RAMP_MIN_Y = 0.0                     # [CONFIG] (0.1.49) ピッチ (vJoy Y) の出力ランプの最小値 0〜0.5。'stick.ramp_min_y'
STICK_RAMP_MAX_X = 1.0                     # [CONFIG] (0.1.49) ロールの出力ランプの最大値 0.5〜1 (1 = 端まで倒して端)。'stick.ramp_max_x'
STICK_MAX_ANGLE_X = 60.0                   # [CONFIG] (0.1.50) ロール: この角度 [度] まで傾けると vJoy X が端。小さいほど敏感。'stick.max_angle_x'
STICK_MAX_ANGLE_Y = 60.0                   # [CONFIG] (0.1.50) ピッチ: この角度まで傾けると vJoy Y が端。'stick.max_angle_y'
STICK_MAX_ANGLE_Z = 60.0                   # [CONFIG] (0.1.50) ヨー (ひねり): この角度まで傾けると vJoy Z が端 (ヨーが敏感なら大きく)。'stick.max_angle_z'
STICK_RAMP_MAX_Y = 1.0                     # [CONFIG] (0.1.49) ピッチの出力ランプの最大値 0.5〜1。'stick.ramp_max_y'


def deadzone_centered(v, dz):
    """(0.1.47) 中央 0.5 の軸 (0〜1) にデッドゾーンをかける (中央から dz 以内は 0.5、その外は端まで引き伸ばす)。"""
    if dz <= 0.0:
        return v
    d = (float(v) - 0.5) * 2.0
    a = abs(d)
    if a <= dz:
        return 0.5
    a = min(1.0, (a - dz) / max(1e-6, 1.0 - dz))
    return 0.5 + (a if d > 0 else -a) / 2.0


def ramp_centered(v, lo, hi):
    """(0.1.49) 中央 0.5 の軸 (0〜1) に出力ランプをかける。中央から lo 以内は 0.5、hi で端、その間はまっすぐ。"""
    if lo <= 0.0 and hi >= 1.0:
        return v
    d = (float(v) - 0.5) * 2.0
    a = abs(d)
    if a <= lo:
        return 0.5
    a = min(1.0, (a - lo) / max(1e-6, hi - lo))
    return 0.5 + (a if d > 0 else -a) / 2.0


def anti_deadzone_centered(v, adz, buf):
    """(0.1.45) 中央 0.5 の軸 (0〜1) にアンチデッドゾーンをかける。"""
    if adz <= 0.0:
        return v
    d = (float(v) - 0.5) * 2.0
    a = abs(d)
    if a <= buf:
        return 0.5
    a = adz + (1.0 - adz) * min(1.0, (a - buf) / max(1e-6, 1.0 - buf))
    return 0.5 + (a if d > 0 else -a) / 2.0


def anti_deadzone_one_sided(v, adz, buf):
    """(0.1.45) 0 から 1 の軸 (スロットル) にアンチデッドゾーンをかける。"""
    if adz <= 0.0:
        return v
    v = float(v)
    if v <= buf:
        return 0.0
    return adz + (1.0 - adz) * min(1.0, (v - buf) / max(1e-6, 1.0 - buf))


# (0.1.47) VIEW: パネルの項目 (命令 'view') を実行している間 (押しっぱなしの間)、頭の向きを vJoy の RX / RY に出す (視点の移動)。
#   AC8 のカットシーンなどで、アナログスティックの視点移動が効かないときの代わり (ユーザーの案 2026-11-26)。離すと RX / RY は元に戻る。
#   スロットルの RX (左手のひねり) / RY (左手の前後) は、THROTTLE_RXRY_OUTPUT = False で出さなくできる (そのとき RX / RY は中央)。
#   スロットルの角度を使うアクションは「気が向いたら」(ユーザー)。今は作っていない。
THROTTLE_RXRY_OUTPUT = True                # [CONFIG] (0.1.47) スロットルの RX / RY を vJoy へ出すか (0.1.46 までは常に出していた)。'throttle.rxry_output'
VIEW_REFS = ('hud', 'room')
VIEW_REF = 'hud'                           # [CONFIG] (0.1.47) 頭の向きの基準: 'hud' = 基準の目から HUD の中心を見た向きが 0 /
                                           #   'room' = ルームの正面 (SteamVR の着座位置のリセットで決まる向き) が 0。'view.ref'
VIEW_RANGE_YAW_DEG = 90.0                  # [CONFIG] (0.1.47) 頭を左右にこの角度向けたら RX が端 (0 か 1)。'view.range_yaw_deg'
VIEW_RANGE_PITCH_DEG = 60.0                # [CONFIG] (0.1.47) 頭を上下にこの角度向けたら RY が端。'view.range_pitch_deg'
VIEW_DEADZONE_DEG = 3.0                    # [CONFIG] (0.1.47) この角度までの向きは 0 (中央) にする。'view.deadzone_deg'
VIEW_INVERT_X = False                      # [CONFIG] (0.1.47) True = 右を向くと RX が小さくなる。'view.invert_x'
VIEW_INVERT_Y = False                      # [CONFIG] (0.1.47) True = 上を向くと RY が小さくなる (既定は上で大きくなる)。'view.invert_y'
VIEW_DOUBLE_BUTTON = 10                    # [CONFIG] (0.1.48) VIEW の項目をダブルクリックしたときに押す vJoy ボタン (項目に "double" が無いとき)。'view.double_button'
                                           #   10 = Xbox パッドの右スティック押し込みを DirectInput にしたときの番号 (ユーザー)。
VIEW_DOUBLE = 'button'                     # [CONFIG] (0.1.51) ダブルクリックで押すもの: 'button' = VIEW_DOUBLE_BUTTON / 'key' = VIEW_DOUBLE_KEY / 'off' = 使わない。'view.double'
VIEW_DOUBLE_KEY = 'V'                      # [CONFIG] (0.1.51) 'key' のときのキー (KEY_SCANCODES の名前)。'view.double_key'
VIEW_DOUBLES = ('button', 'key', 'off')
THROTTLE_SENSITIVITY = 1.4                 # [CONFIG] (0.1.52) スロットルの感度 (手の動き × これ)。大きいほど短い距離で 0〜100%。'throttle.sensitivity'
CRUISE_TRAVEL_CUT = 0.0                    # [CONFIG] (0.1.52) クルーズ中につかんだとき、稼働距離を何 % 短くするか (0〜90)。'cruise.travel_cut'
CRUISE_TRAVEL_CUT_CENTER = 0.0             # [CONFIG] (0.1.52) C クルーズ (センター) のときの同じもの。'cruise.travel_cut_center'
PANEL_BG_ALPHA = 0.43                      # [CONFIG] (0.1.52) パネルの背景の濃さ 0 (透明)〜1 (透けない)。0.43 ≒ 0.1.51 までの 110 / 255。'panel.bg_alpha'
PANEL_TEXT_SCALE = 1.0                     # [CONFIG] (0.1.61) パネルの文字 (項目と階層) の大きさの倍率 (0.5〜2.0)。扇形に入らないときは今までどおり縮める。'panel.text_scale'
PANEL_TILT_DEG = 0.0                       # [CONFIG] (0.1.52) パネルの傾き [度]。プラスで上の端が奥へ倒れる (斜面を見上げる形)。'panel.tilt_deg'
CRUISE_ADJUST = 'temporary'                # [CONFIG] (0.1.43) クルーズ中にスロットルをつかんで動かしたとき: 'temporary' = つかんでいる間だけレバーの値
                                           #   (離すとクルーズの値に戻る) / 'set' = 離したところを新しいクルーズの値にする / 'locked' = 動かしても変わらない。'cruise.adjust'
THROTTLE_MODES = ('A', 'B')
BRAKE_METHODS = ('pseudo', 'axis', 'button')
BRAKE_AXES = ('HID_USAGE_X', 'HID_USAGE_Y', 'HID_USAGE_Z', 'HID_USAGE_RX', 'HID_USAGE_RY', 'HID_USAGE_RZ', 'HID_USAGE_SL0', 'HID_USAGE_SL1')
CRUISE_ACTIONS = ('toggle', 'on', 'off', 'center')
CRUISE_ADJUSTS = ('temporary', 'set', 'locked')
# --- (0.1.61) 起動時の設定 ---------------------------------------------------------------------------
# HUD を作る前に、起動するプロファイルの settings から [CONFIG] の変数を上書きする (ユーザー 2026-12-05: プログラムにしか無い
# 変数を GUI からも変えたい)。HUD の段や大きさは起動時に作るので、変えたら次の起動から効く (VC コンソールにもそう書く)。
# (settings の名前, 変数の名前, 種類 'bool' / 'float' / 'text', 下限, 上限)。'hud.board_dist_m' は HUD_PLATE_POS の z (奥行き)。
# 'exp.' は実験・デバッグ用 (VC コンソールの「実験・デバッグ」の見出し)。
STARTUP_SETTINGS = [
    ('hud.board_dist_m', 'HUD_PLATE_POS', 'float', 0.3, 2.0),            # 板の距離 [m] (目から板まで。部品の角度は保つ)
    ('hud.mnvr_text', 'HUD_BMARK_TEXT', 'text', None, None),             # MNVR の印の文字
    ('hud.brake_text', 'HUD_BRAKE_TEXT', 'text', None, None),            # BRAKE の印の文字
    ('hud.mnvr_hold_sec', 'HUD_MNVR_HOLD_SEC', 'float', 0.0, 10.0),
    ('hud.brake_hold_sec', 'HUD_BRAKE_HOLD_SEC', 'float', 0.0, 10.0),
    ('hud.depth_distance_m', 'HUD_DEPTH_DISTANCE_M', 'float', 0.0, 200.0),   # FAR / FAKEFAR で見せる遠さ [m]
    ('hud.fakefar_dist_m', 'HUD_FAKEFAR_DIST_M', 'float', 0.0, 5.0),     # FAKEFAR のオーバーレイを板から奥に置く距離 [m]
    ('hud.far_window_clip', 'HUD_FAR_WINDOW_CLIP', 'bool', None, None),  # FAR で覗く窓の形に切り抜く
    ('hud.part_angle_scale', 'HUD_PART_ANGLE_SCALE', 'float', 0.3, 1.5), # 部品の密度 (配置表の角度に掛ける倍率)
    ('hud.scale', 'HUD_SCALE', 'float', 0.4, 1.5),                       # 部品の大きさ
    ('hud.row_bg_alpha', 'HUD_PANEL_ALPHA', 'float', 0.0, 1.0),          # 通知の段などの黒い薄板の濃さ
    ('hud.clock', 'HUD_CLOCK_ENABLED', 'bool', None, None),
    ('hud.clock_tenths', 'HUD_CLOCK_TENTHS', 'bool', None, None),
    ('hud.version_show', 'HUD_VERSION_SHOW', 'bool', None, None),
    ('hud.splash_sec', 'HUD_SPLASH_SEC', 'float', 0.0, 30.0),
    ('hud.log', 'HUD_LOG_ENABLED', 'bool', None, None),
    ('hud.ind_sec', 'HUD_IND_SEC', 'float', 0.0, 60.0),                 # 通知の段 (pulse) を残す秒数の既定 (項目の sec が優先)
    ('hud.bank_scale', 'HUD_BANK_SCALE', 'bool', None, None),            # クロスヘアの下のバンク角の目盛り
    ('hud.debug_crosshair', 'HUD_DEBUG_CROSSHAIR', 'bool', None, None),  # 基準の目の真正面の十字線 (U キーでも切り替え)
    ('exp.cruise', 'CRUISE_MODE_ENABLED', 'bool', None, None),
    ('exp.panel_press_sec', 'PANEL_PRESS_SEC', 'float', 0.02, 1.0),
    ('exp.config_gesture_sec', 'CONFIG_GESTURE_SEC', 'float', 0.5, 5.0),
    ('exp.joy_legacy_scaling', 'JOY_LEGACY_SCALING', 'bool', None, None),
    ('exp.joy_align_to_grab_heading', 'JOY_ALIGN_TO_GRAB_HEADING', 'bool', None, None),
    ('exp.hud_opacity', 'HUD_OPACITY', 'float', 0.1, 1.0),
    ('exp.hud_softness', 'HUD_SOFTNESS', 'float', 0.0, 1.0),
    ('exp.hud_render_scale', 'HUD_RENDER_SCALE', 'float', 0.5, 3.0),
    ('exp.hud_glow_strength', 'HUD_GLOW_STRENGTH', 'float', 0.0, 1.0),
    ('exp.hud_font_test', 'HUD_FONT_TEST', 'bool', None, None),
    ('exp.throttle_limiter', 'THROTTLE_ACCELERATOR_LIMITTER', 'bool', None, None),
    ('exp.throttle_limit_ratio', 'THROTTLE_ACCEL_LIMIT_RATIO', 'float', 0.1, 1.0),
    ('exp.panel_hide_right_in_pov', 'PANEL_HIDE_RIGHT_IN_POV', 'bool', None, None),
]
HUD_TEXT_OK_CHARS = 'ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789 /.-+'   # (0.1.61) HUD の文字 (Hornet) で安全に描ける字


def apply_startup_settings(settings):
    """(0.1.61) STARTUP_SETTINGS を settings から [CONFIG] の変数に入れる。おかしい値は使わない。変えた名前のリストを返す。
    文字や段に関わる変数が変わったら、通知の段 (HUD_NOTICE_ROWS) を作り直す。HUD を作る前に呼ぶ。"""
    global HUD_NOTICE_ROWS, HUD_PLATE_POS
    g = globals()
    done = []
    for key, name, kind, lo, hi in STARTUP_SETTINGS:
        if not isinstance(settings, dict) or key not in settings:
            continue
        v = settings[key]
        try:
            if kind == 'bool':
                if not isinstance(v, bool):
                    raise ValueError
            elif kind == 'float':
                if isinstance(v, bool) or not isinstance(v, (int, float)):
                    raise ValueError
                v = max(float(lo), min(float(hi), float(v)))
            elif kind == 'text':                 # 空 = None (MNVR は元の絵 Bmark.png、BRAKE は出さない)
                v = str(v if v is not None else '').strip().upper() or None
                if v is not None and any(c not in HUD_TEXT_OK_CHARS for c in v):
                    raise ValueError
        except ValueError:
            print("[Settings] Warning: {} の値 {!r} は使えません ({})。[CONFIG] の値のままにします".format(key, settings[key], kind))
            continue
        if key == 'hud.board_dist_m':
            k = float(v) / max(0.05, abs(float(HUD_PLATE_POS[2])))     # 板と覗く窓の実寸も同じ割合で (見える角度を保つ)
            HUD_PLATE_POS = (HUD_PLATE_POS[0], HUD_PLATE_POS[1], -float(v))
            g['HUD_BOARD_BASE_M'] = tuple(float(x) * k for x in HUD_BOARD_BASE_M)
            g['HUD_WINDOW_BASE_M'] = tuple(float(x) * k for x in HUD_WINDOW_BASE_M)
        else:
            g[name] = v
        done.append('{} = {}'.format(key, v))
    if done:
        HUD_NOTICE_ROWS = hud_build_notice_rows()
        print("[Settings] 起動時の設定: {}".format(', '.join(done)))
    return done


DRIVE_ASSIST_SETTINGS = [   # (settings の名前, [CONFIG] の変数名, 種類, 下限, 上限, 選べる値)
    ('throttle.mode', 'THROTTLE_MODE', 'choice', None, None, THROTTLE_MODES),
    ('throttle.b_center_neutral', 'THROTTLE_B_CENTER_NEUTRAL', 'bool', None, None, None),
    ('brake.method', 'BRAKE_METHOD', 'choice', None, None, BRAKE_METHODS),
    ('brake.max', 'BRAKE_MAX', 'float', 0.0, 1.0, None),
    ('brake.curve', 'BRAKE_CURVE', 'float', 0.2, 5.0, None),
    ('brake.smooth_sec', 'BRAKE_SMOOTH_SEC', 'float', 0.0, 1.0, None),
    ('brake.start', 'BRAKE_START', 'float', 0.0, 0.9, None),
    ('brake.full', 'BRAKE_FULL', 'float', 0.1, 1.0, None),
    ('brake.axis', 'BRAKE_AXIS', 'choice', None, None, BRAKE_AXES),
    ('brake.button', 'BRAKE_BUTTON', 'int', 1, 128, None),
    ('brake.button_on', 'BRAKE_BUTTON_ON', 'float', 0.0, 1.0, None),
    ('panel.double_click_sec', 'PANEL_DOUBLE_CLICK_SEC', 'float', 0.1, 1.5, None),     # 0.1.48: 改名 (旧 cruise.double_click_sec)
    ('cruise.double_tilt_sec', 'CRUISE_DOUBLE_TILT_SEC', 'float', 0.1, 1.5, None),
    ('cruise.exit_on_move', 'CRUISE_EXIT_ON_MOVE', 'float_or_none', 0.0, 1.0, None),
    ('cruise.adjust', 'CRUISE_ADJUST', 'choice', None, None, CRUISE_ADJUSTS),
    ('stick.anti_deadzone_x', 'STICK_ANTI_DEADZONE_X', 'float', 0.0, 0.5, None),     # 0.1.45
    ('stick.anti_deadzone_y', 'STICK_ANTI_DEADZONE_Y', 'float', 0.0, 0.5, None),
    ('stick.anti_deadzone_z', 'STICK_ANTI_DEADZONE_Z', 'float', 0.0, 0.5, None),
    ('throttle.anti_deadzone', 'THROTTLE_ANTI_DEADZONE', 'float', 0.0, 0.5, None),
    ('stick.adz_buffer', 'STICK_ADZ_BUFFER', 'float', 0.0, 0.2, None),
    ('stick.deadzone_x', 'STICK_DEADZONE_X', 'float', 0.0, 0.5, None),              # 0.1.47
    ('stick.deadzone_y', 'STICK_DEADZONE_Y', 'float', 0.0, 0.5, None),
    ('stick.deadzone_z', 'STICK_DEADZONE_Z', 'float', 0.0, 0.5, None),
    ('stick.ramp_min_x', 'STICK_RAMP_MIN_X', 'float', 0.0, 0.5, None),              # 0.1.49
    ('stick.ramp_min_y', 'STICK_RAMP_MIN_Y', 'float', 0.0, 0.5, None),
    ('stick.ramp_max_x', 'STICK_RAMP_MAX_X', 'float', 0.5, 1.0, None),
    ('stick.ramp_max_y', 'STICK_RAMP_MAX_Y', 'float', 0.5, 1.0, None),
    ('stick.max_angle_x', 'STICK_MAX_ANGLE_X', 'float', 10.0, 120.0, None),         # 0.1.50
    ('stick.max_angle_y', 'STICK_MAX_ANGLE_Y', 'float', 10.0, 120.0, None),
    ('stick.max_angle_z', 'STICK_MAX_ANGLE_Z', 'float', 10.0, 120.0, None),
    ('throttle.accel_threshold', 'THROTTLE_ACCEL_THRESHOLD', 'float', 0.0, 0.2, None),   # 0.1.47: 黄色の領域に入る押し込みの速さ
    ('throttle.rxry_output', 'THROTTLE_RXRY_OUTPUT', 'bool', None, None, None),          # 0.1.47: VIEW
    ('view.ref', 'VIEW_REF', 'choice', None, None, VIEW_REFS),
    ('view.range_yaw_deg', 'VIEW_RANGE_YAW_DEG', 'float', 10.0, 180.0, None),
    ('view.range_pitch_deg', 'VIEW_RANGE_PITCH_DEG', 'float', 10.0, 90.0, None),
    ('view.deadzone_deg', 'VIEW_DEADZONE_DEG', 'float', 0.0, 30.0, None),
    ('view.invert_x', 'VIEW_INVERT_X', 'bool', None, None, None),
    ('view.invert_y', 'VIEW_INVERT_Y', 'bool', None, None, None),
    ('view.double', 'VIEW_DOUBLE', 'choice', None, None, VIEW_DOUBLES),                # 0.1.51
    ('throttle.sensitivity', 'THROTTLE_SENSITIVITY', 'float', 0.3, 5.0, None),          # 0.1.52
    ('cruise.travel_cut', 'CRUISE_TRAVEL_CUT', 'float', 0.0, 90.0, None),
    ('cruise.travel_cut_center', 'CRUISE_TRAVEL_CUT_CENTER', 'float', 0.0, 90.0, None),
    ('panel.bg_alpha', 'PANEL_BG_ALPHA', 'float', 0.0, 1.0, None),
    ('panel.bg_shape', 'PANEL_BG_SHAPE', 'choice', None, None, ('circle', 'square', 'none')),
    ('panel.tilt_deg', 'PANEL_TILT_DEG', 'float', -30.0, 80.0, None),
    ('panel.side_offset_m', 'PANEL_SIDE_OFFSET_M', 'float', 0.0, 0.5, None),
    ('panel.below_gap_m', 'PANEL_BELOW_HUD_GAP_M', 'float', -0.3, 0.5, None),
    ('panel.width_m', 'PANEL_OVERLAY_WIDTH_M', 'float', 0.05, 0.5, None),             # 0.1.61: パネルの幅
    ('panel.text_scale', 'PANEL_TEXT_SCALE', 'float', 0.5, 2.0, None),                # 0.1.61: パネルの文字の倍率
    ('panel.select_mark', 'PANEL_SELECT_MARK', 'choice', None, None, ('sector', 'arrow', 'both')),   # 0.1.61: 扇形 / 矢印 / 両方
    ('panel.arrow_scale', 'PANEL_ARROW_SCALE', 'float', 0.2, 2.0, None),               # 0.1.61: 矢印の長さ
    ('panel.inner_ring', 'PANEL_INNER_RING', 'bool', None, None, None),                # 0.1.61: 中心の円
    ('panel.stick_dot', 'PANEL_STICK_DOT', 'bool', None, None, None),                  # 0.1.61: スティックの位置の点 (◎)
    ('panel.aspect', 'PANEL_ASPECT', 'float', 1.0, 2.0, None),                         # 0.1.61: 横長の割合
    ('view.double_button', 'VIEW_DOUBLE_BUTTON', 'int', 1, 128, None),
    ('view.double_key', 'VIEW_DOUBLE_KEY', 'choice', None, None, tuple(sorted(KEY_SCANCODES.keys()))),
    ('panel.tilt_exec', 'PANEL_TILT_EXEC', 'choice', None, None, PANEL_TILT_EXECS),       # 0.1.54: 0.1.53 の定数を設定に
    ('panel.tilt_exec_min', 'PANEL_TILT_EXEC_MIN', 'float', 0.5, 0.98, None),
    ('panel.rearm_margin', 'PANEL_TILT_REARM_MARGIN', 'float', 0.0, 0.2, None),
    ('panel.slide_exec', 'PANEL_TILT_SLIDE_EXEC', 'bool', None, None, None),
    ('config.flick_min', 'CONFIG_FLICK_MIN', 'float', 0.5, 1.0, None),
    ('config.flick_back', 'CONFIG_FLICK_BACK', 'float', 0.3, 0.95, None),
    ('panel.select_shape', 'PANEL_SELECT_SHAPE', 'choice', None, None, ('straight', 'arc')),
    ('hud.window_scale', 'HUD_WINDOW_SCALE', 'float', 0.3, 1.5, None),                  # 0.1.60: 覗く窓の大きさ (全体)
    ('hud.window_width_scale', 'HUD_WINDOW_WIDTH_SCALE', 'float', 0.3, 2.0, None),      # 0.1.60: 覗く窓の横幅
    ('panel.stick_deadzone', 'PANEL_STICK_DEADZONE', 'float', 0.2, 0.95, None),        # 0.1.55
    ('panel.stick_release', 'PANEL_STICK_RELEASE', 'float', 0.1, 0.9, None),
    ('config.exec', 'CONFIG_EXEC', 'choice', None, None, ('flick', 'hold')),
    ('config.flick_return_sec', 'CONFIG_FLICK_RETURN_SEC', 'float', 0.05, 1.0, None),
    ('panel.select_alpha', 'PANEL_SELECT_ALPHA', 'float', 0.0, 1.0, None),
]


def _assist_setting(settings, key, default, kind, lo=None, hi=None, choices=None, where='settings'):
    """(0.1.42) settings[key] を読む。kind = 'float' / 'int' / 'bool' / 'choice' / 'float_or_none'。
    書いていなければ default。おかしい値なら警告して default。"""
    if key not in settings:
        return default
    v = settings[key]
    try:
        if kind == 'bool':
            if isinstance(v, bool):
                return v
            raise ValueError('true か false')
        if kind == 'choice':
            if v in choices:
                return v
            raise ValueError(' / '.join(str(c) for c in choices) + ' のどれか')
        if kind == 'float_or_none' and v is None:
            return None
        if isinstance(v, bool):
            raise ValueError('数で書く')
        v = int(v) if kind == 'int' else float(v)
        if (lo is not None and v < lo) or (hi is not None and v > hi):
            raise ValueError('{} 〜 {}'.format(lo, hi))
        return v
    except Exception as e:
        print("[Assist] Warning: {} の '{}' = {!r} は使えません ({})。{!r} を使います".format(where, key, settings[key], e, default))
        return default


def _axis_short(axis):
    return str(axis).replace('HID_USAGE_', '')


class DriveAssist(object):
    """(0.1.42) ブレーキとクルーズとスロットルの A / B モード (上の説明)。Joystick が 1 つ持ち、プロファイルを読むたびに作り直す。
    vJoy には書かない。brake_frame() でブレーキの量を進め、throttle_outputs() が「どの軸に何を出すか」を返す。
    クルーズを切ったときにスロットルを合わせてほしい値は pop_events() で Joystick が受け取る。"""

    def __init__(self, settings=None):
        settings = settings or {}
        if 'cruise.double_click_sec' in settings and 'panel.double_click_sec' not in settings:   # 0.1.48: 改名した。古いプロファイルも読む
            settings = dict(settings)
            settings['panel.double_click_sec'] = settings['cruise.double_click_sec']
            print("[Assist] 'cruise.double_click_sec' は 'panel.double_click_sec' に名前が変わりました。今の値をそのまま使います (プロファイルの名前を直すと、この行は出なくなる)")
        self.cfg = {}
        for key, cname, kind, lo, hi, choices in DRIVE_ASSIST_SETTINGS:
            self.cfg[key] = _assist_setting(settings, key, globals()[cname], kind, lo, hi, choices)
        if self.cfg['brake.start'] >= self.cfg['brake.full']:
            print("[Assist] Warning: brake.start ({}) は brake.full ({}) より小さくしてください。[CONFIG] の値を使います".format(
                self.cfg['brake.start'], self.cfg['brake.full']))
            self.cfg['brake.start'], self.cfg['brake.full'] = BRAKE_START, BRAKE_FULL
        self.brake = 0.0             # なめらかにしたブレーキの量 0〜1 (brake.max を掛ける前)
        self.brake_out = 0.0         # brake.max を掛けた量 = 出すブレーキ
        self.brake_peak = 0.0        # 今回の引きでいちばん強かった量 (0 に戻ったときのログ用)
        self.brake_cfg = self.cfg    # 今のブレーキの設定 (項目の args で上書きしたもの)
        self._item_cache = {}
        self._btn = None             # 'button' の方式で押している vJoy ボタン (無ければ None)
        self._last_t = None
        self.cruise_on = False
        self.cruise_center = False
        self.cruise_value = None     # 標準のクルーズで保つ値 (入ったときのスロットルの値)
        self._lever_at_on = None     # 入ったときのレバーの値 (cruise.exit_on_move 用)
        self._last_click = None      # 1 回目の半押しの時刻 (ダブルクリック待ち)
        self._last_tilt = None       # (時刻, 項目) 1 回目の倒し
        self._events = []

    # --- 設定 ---
    def _item_cfg(self, args):
        """ブレーキの項目の args で上書きした設定。同じ args は使い回す (毎フレーム警告を出さないため)。"""
        if not args:
            return self.cfg
        key = repr(sorted((str(k), repr(v)) for k, v in args.items()))
        cfg = self._item_cache.get(key)
        if cfg is None:
            sub = {}
            for k, v in args.items():
                sub['brake.' + str(k)] = v
            cfg = dict(self.cfg)
            for k, cname, kind, lo, hi, choices in DRIVE_ASSIST_SETTINGS:
                if k.startswith('brake.') and k in sub:
                    cfg[k] = _assist_setting(sub, k, self.cfg[k], kind, lo, hi, choices, where='ブレーキの項目の args')
            if cfg['brake.start'] >= cfg['brake.full']:
                cfg['brake.start'], cfg['brake.full'] = self.cfg['brake.start'], self.cfg['brake.full']
            self._item_cache[key] = cfg
        return cfg

    def summary(self):
        c = self.cfg
        if c['throttle.mode'] == 'B':
            thr = 'B (アクセル SL0 / ブレーキ SL1{})'.format('、レバーの真ん中がニュートラル' if c['throttle.b_center_neutral'] else '')
        else:
            thr = 'A (RZ)'
        return "[Assist] スロットル {}、ブレーキ {} (最大 {:.0f}%、曲がり {:.1f}、なめらか {:.2f} 秒、{:.2f}〜{:.2f})、クルーズ {} (ダブルクリック {:.2f} 秒)".format(
            thr, self._method_text(c), c['brake.max'] * 100, c['brake.curve'], c['brake.smooth_sec'], c['brake.start'], c['brake.full'],
            '使う' if CRUISE_MODE_ENABLED else '使わない', c['panel.double_click_sec'])

    def _method_text(self, cfg):
        if self.cfg['throttle.mode'] == 'B':
            return 'SL1'
        m = cfg['brake.method']
        if m == 'pseudo':
            return '疑似 (RZ から引く)'
        if m == 'axis':
            return '軸 {}'.format(_axis_short(cfg['brake.axis']))
        return 'ボタン {} ({:.0f}% 以上)'.format(cfg['brake.button'], cfg['brake.button_on'] * 100)

    def throttle_axes_text(self):
        return 'SL0 / SL1' if self.cfg['throttle.mode'] == 'B' else 'RZ'

    def brake_text(self, args, side):
        """BRAKE の項目を実行したときの [Panel] の行の後ろの文。"""
        cfg = self._item_cfg(args)
        hand = '左' if side == 'left_game' else '右'
        m = cfg['brake.method']
        if self.cfg['throttle.mode'] == 'B':
            dest = 'vJoy SL1 に出す (B モード)'
        elif m == 'pseudo':
            dest = 'vJoy RZ (スロットル) から引く'
        elif m == 'axis':
            dest = 'vJoy {} に出す'.format(_axis_short(cfg['brake.axis']))
        else:
            dest = '{:.0f}% 以上で vJoy ボタン {} を押す'.format(cfg['brake.button_on'] * 100, cfg['brake.button'])
        return 'ブレーキ: {}トリガーの引き具合を {} (選んでいる間ずっと)'.format(hand, dest)

    # --- ブレーキ ---
    def brake_frame(self, value, active, args, now):
        """毎フレーム。active = ブレーキの項目を選んでいるか、value = その側のトリガーの値 0〜1。返り値 = 出すブレーキの量 0〜1。"""
        cfg = self._item_cfg(args) if active else self.brake_cfg
        dt = 0.0 if self._last_t is None else max(0.0, min(0.1, now - self._last_t))
        self._last_t = now
        target = 0.0
        if active and value is not None:
            x = (float(value) - cfg['brake.start']) / (cfg['brake.full'] - cfg['brake.start'])
            x = max(0.0, min(1.0, x))
            target = x ** cfg['brake.curve'] if x > 0.0 else 0.0
        sm = cfg['brake.smooth_sec']
        if sm <= 0.0:
            self.brake = target
        elif dt > 0.0:
            self.brake += (target - self.brake) * (1.0 - math.exp(-dt / sm))
        if target == 0.0 and self.brake < 0.002:
            self.brake = 0.0
        self.brake_cfg = cfg
        was = self.brake_out
        self.brake_out = self.brake * cfg['brake.max']
        if self.brake_out > 0.0:
            self.brake_peak = max(self.brake_peak, self.brake_out)
        elif was > 0.0:
            print("[Brake] 0 に戻った (いちばん強いとき {:.0f}%)".format(self.brake_peak * 100))
            self.brake_peak = 0.0
        return self.brake_out

    # --- クルーズ ---
    def cruise_target(self):
        """クルーズで保つスロットルの値 0〜1。"""
        if CRUISE_MODE_Power is not None:
            try:
                return max(0.0, min(1.0, float(CRUISE_MODE_Power)))
            except Exception:
                pass
        if self.cruise_center:
            return 0.5
        return 0.5 if self.cruise_value is None else self.cruise_value

    def _pct(self, v):
        return '{:.0f}%'.format(max(0.0, min(1.0, v)) * 100)

    def cruise_command(self, action, lever, now):
        """CRUISE の項目をトリガーで実行した (半押しが成り立った)。返り値 = ログの文。"""
        if not CRUISE_MODE_ENABLED:
            return 'vJoy へは出さない (CRUISE_MODE_ENABLED = False)'
        if action == 'toggle':
            last = self._last_click
            if last is None or now - last > self.cfg['panel.double_click_sec']:
                self._last_click = now
                return 'もう一度すぐ引くとクルーズを{} (まだ vJoy へは出さない)'.format('切る' if self.cruise_on else '入れる')
            self._last_click = None
            action = 'off' if self.cruise_on else 'on'
        if action == 'on':
            if self.cruise_on:
                return 'もうクルーズ中 (vJoy {} は {} のまま)'.format(self.throttle_axes_text(), self._pct(self.cruise_target()))
            self.cruise_on = True
            self.cruise_value = float(lever)
            self._lever_at_on = float(lever)
            return 'クルーズに入る: vJoy {} を {} に保つ{}'.format(
                self.throttle_axes_text(), self._pct(self.cruise_target()), ' (センター)' if self.cruise_center else '')
        if action == 'off':
            return self.cruise_off('トリガー')
        return self.toggle_center()

    def cruise_off(self, why):
        if not self.cruise_on:
            return 'クルーズ中ではない (vJoy へは出さない)'
        v = self.cruise_target()
        self.cruise_on = False
        self._events.append(('lever_to', v))
        return 'クルーズを切る ({}): vJoy {} はスロットルに戻す ({} から続ける)'.format(why, self.throttle_axes_text(), self._pct(v))

    def toggle_center(self):
        self.cruise_center = not self.cruise_center
        mode = 'センター (50%、CRUISE C)' if self.cruise_center else '標準 (入ったときの値を保つ)'
        if self.cruise_on:
            return 'クルーズを{}に切り替え: vJoy {} を {} に'.format(mode, self.throttle_axes_text(), self._pct(self.cruise_target()))
        return '次のクルーズは{} (vJoy へはまだ出さない)'.format(mode)

    def cruise_tilt(self, now, key):
        """CRUISE ('toggle') の項目へスティックを倒した。2 回目なら標準 / センターを切り替えて、ログの文を返す。"""
        last = self._last_tilt
        if last is not None and last[1] == key and now - last[0] <= self.cfg['cruise.double_tilt_sec']:
            self._last_tilt = None
            return self.toggle_center()
        self._last_tilt = (now, key)
        return None

    def check_move(self, lever, grabbed):
        """cruise.exit_on_move: つかんだスロットルを入ったときから大きく動かしたらクルーズを切る。切ったらログの文。"""
        lim = self.cfg['cruise.exit_on_move']
        if not self.cruise_on or lim is None or not grabbed or self._lever_at_on is None:
            return None
        if abs(float(lever) - self._lever_at_on) < lim:
            return None
        self.cruise_on = False
        return 'スロットルを動かしたのでクルーズを切る: vJoy {} はスロットルの値 ({}) に戻す'.format(self.throttle_axes_text(), self._pct(lever))

    def pop_events(self):
        ev, self._events = self._events, []
        return ev

    # --- 出力 ---
    def adjust_grab(self, grabbed):
        """(0.1.43) クルーズ中にスロットルをつかんだ / 離した。返り値 = レバーを合わせてほしい値 (無ければ None) とログの文。
        つかんだ瞬間: レバーをクルーズの値に合わせる (出力が跳ばない)。離した瞬間: 'set' ならそこを新しいクルーズの値にする。"""
        mode = self.cfg['cruise.adjust']
        was = getattr(self, '_adjusting', False)
        if not self.cruise_on or mode == 'locked':
            self._adjusting = False
            return None, None
        if grabbed and not was:
            self._adjusting = True
            self._lever_at_on = self.cruise_target()
            return self.cruise_target(), None
        if not grabbed and was:
            self._adjusting = False
            if mode == 'set':
                return ('set', None)
            return self.cruise_target(), 'スロットルを離したのでクルーズの値 ({}) に戻す'.format(self._pct(self.cruise_target()))
        return None, None

    def adjust_set(self, lever):
        """(0.1.43) 'set': 離したレバーの値を新しいクルーズの値にする (センターは外す)。"""
        self.cruise_value = float(lever)
        self.cruise_center = False
        return 'クルーズの値を {} にした (スロットルを離したところ)'.format(self._pct(lever))

    def throttle_outputs(self, lever):
        """今のレバーの値から、vJoy に出す値を返す: {'rz': 0〜1, 'sl0': 0〜1 か None, 'sl1': 0〜1 か None,
        'axis': (軸の名前, 0〜1) か None, 'buttons': [(番号, 押す / 離す), ...] (変わったときだけ), 'hud_throttle': HUD のバーの値}。
        (0.1.43) クルーズ中でも、つかんで一時調整している間はレバーの値。"""
        thr = self.cruise_target() if (self.cruise_on and not getattr(self, '_adjusting', False)) else float(lever)
        out = {'rz': thr, 'sl0': None, 'sl1': None, 'axis': None, 'buttons': [], 'hud_throttle': thr}
        b = self.brake_out
        cfg = self.brake_cfg
        want = None
        if self.cfg['throttle.mode'] == 'B':
            if self.cfg['throttle.b_center_neutral']:
                acc = max(0.0, (thr - 0.5) * 2.0)
                lever_brake = max(0.0, (0.5 - thr) * 2.0)
            else:
                acc, lever_brake = thr, 0.0
            out['sl0'] = acc
            out['sl1'] = max(lever_brake, b)
        else:
            m = cfg['brake.method']
            if m == 'pseudo':
                out['rz'] = max(0.0, thr - b)
                out['hud_throttle'] = out['rz']
            elif m == 'axis':
                out['axis'] = (cfg['brake.axis'], b)
            else:
                th = cfg['brake.button_on']
                num = int(cfg['brake.button'])
                on = (b >= th * 0.8) if self._btn == num else (b >= th)
                want = num if (on and b > 0.0) else None
        if want != self._btn:
            if self._btn is not None:
                out['buttons'].append((self._btn, False))
            if want is not None:
                out['buttons'].append((want, True))
            self._btn = want
        return out

    def release(self):
        """押しているブレーキのボタンを離す指示 (プロファイルの切り替えの前)。返り値 = [(番号, False)]。"""
        if self._btn is None:
            return []
        b, self._btn = self._btn, None
        return [(b, False)]

    def status_lines(self):
        lines = [self.summary()]
        lines.append("[Assist] ブレーキ {:.0f}% (方式 {})、クルーズ {}{}".format(
            self.brake_out * 100, self._method_text(self.brake_cfg),
            ('中 ' + self._pct(self.cruise_target())) if self.cruise_on else 'なし',
            '、センター' if self.cruise_center else ''))
        return lines


# ==============================================================================
# コンフィグモード ConfigMode  (0.1.43)
# ==============================================================================
# ■ 決まり (正本は非公開の作業メモの「01 の 3.2・3.4・3.5」と「04 の 2 章」。ここはそれをコードにしたもの)
#   - 出入り: 両スティックを上 (真上から CONFIG_GESTURE_ANGLE_DEG 以内、倒し量 CONFIG_GESTURE_MIN 以上) に CONFIG_GESTURE_SEC 保つ (Q6)。
#     両方が上になった時点で候補にし、その間は左右のパネルの選び・移動・実行をまとめて止める (R2)。HUD の段に進み具合を出す。
#     途中でどちらかが外れたら取り消し。出入りしたあとも取り消したあとも、両スティックが中央に戻るまで普通の入力に戻さない。
#     十字キーモードの間は入れない。ゲームのパネルの項目 "command": "config" でも入れる。
#   - 入ったとき: パネルの項目で押しているボタンと、押している入力を全部離す。その後は割り当ての命令を呼ばない (ゲームへ出さない)。
#     CONFIG_HOLD_AXES なら、操縦桿とスロットルの軸は入ったときの値のまま (クルーズも続く)。ブレーキは効かせない。
#   - 出たとき: ゲームのパネルの階層と選びはそのまま。スロットルのつかみ直しの基準を合わせ直す (跳ばないように)。
#   - 左 = コンフィグメニュー (8 項目固定。ルートの 1 は何もしない予約、下の階層の 1 は戻る)。スティックで選ぶと選びは残る。
#     フォルダと「戻る」は、倒したまま CONFIG_TILT_CONFIRM_SEC たつと動く (トリガー不要。出入りの操作とぶつからないよう少し待つ)。
#     項目は左トリガーの半押しで実行する (選択肢の項目は次の値へ、動作の項目は実行、プロファイルは切り替え)。
#   - 右 = 補助: 左で設定の項目を選んでいる間、その値の変え方を出す。選択肢 = 1〜n に値 / 数値 = 1 +小 2 -小 3 +大 4 -大 5 既定 6 元に戻す。
#     倒したまま CONFIG_TILT_CONFIRM_SEC で 1 回実行 (中央に戻してまた倒すと、もう 1 回)。選びは戻すと消える。
#   - 変えた値はすぐ効かせ、users/ のファイルに自動で保存する (プロファイルの settings は users/profiles/、HUD の見せ方は users/vc_user.json)。
#     throttle.mode を変えたら、同じプロファイルを読み直す (元のトリガーの軸の割り当てを戻すため)。
#   - プロファイルの一覧は自動で作る (2〜7 番、あふれたら 8 番 = 次へ)。切り替えたら PREV (直前の 1 件に戻す) が先頭に出る (Q26)。
CONFIG_GESTURE_SEC = 1.5                   # [CONFIG] (0.1.43) 両スティックを上に保つ時間 [秒] (01 の 3.4 は 1〜2 秒)
CONFIG_GESTURE_ANGLE_DEG = 30.0            # [CONFIG] (0.1.43) 真上からこの角度以内なら「上」
CONFIG_GESTURE_MIN = 0.70                  # [CONFIG] (0.1.43) 「上」とみなす倒し量 (R2 の確かめの道具と同じ 0.7)
CONFIG_TILT_CONFIRM_SEC = 0.25             # [CONFIG] (0.1.43) CONFIG_EXEC = 'hold' のとき、倒しただけで動く項目の待ち [秒]
CONFIG_EXECS = ('flick', 'hold')
CONFIG_EXEC = 'flick'                      # [CONFIG] (0.1.45) 'config.exec' (0.1.55)。コンフィグのパネルの実行: 'flick' = 倒しきって素早く中央に戻したとき (VRChat の
                                           #   アクションメニュー風。倒したままでは何も起きない) / 'hold' = 倒したまま CONFIG_TILT_CONFIRM_SEC (0.1.44 まで)。
                                           #   どちらでも、左トリガーの半押しで左の選んでいる項目を実行できる
CONFIG_FLICK_MIN = 0.80                    # [CONFIG] (0.1.45) 'flick': 倒しきったとみなす倒し量 (0.1.53: 0.85 → 0.80、ユーザー案「80% を行き戻り」)。'config.flick_min' (0.1.54)
CONFIG_FLICK_BACK = 0.75                   # [CONFIG] (0.1.53) 'flick': 倒しきった後、これ未満に戻したら実行 (0.1.52 までは PANEL_STICK_RELEASE 未満 = 中央まで)。'config.flick_back' (0.1.54)。
                                           #   戻しを小さくして、押し直すときに角度がずれて隣を選ぶのを防ぐ (#154/006)。実行したら、もう一度倒しきるまで実行しない
CONFIG_FLICK_RETURN_SEC = 0.25             # [CONFIG] (0.1.45) 'flick': 倒しきった所から戻し (CONFIG_FLICK_BACK 未満) までをこの時間以内にしたら実行。'config.flick_return_sec' (0.1.55)
CONFIG_HOLD_AXES = True                    # [CONFIG] (0.1.43) コンフィグ中、操縦桿とスロットルの軸を入ったときの値のままにする (False = 動かせる)
RIGHT_PANEL_BLOCKED_BY_LEFT = True         # [CONFIG] (0.1.43) 左スティックを倒している間は右パネルを動かさない (01 の 3.4。出入りの操作と右パネルの 1 番がぶつからないように)


def stick_is_up(x, y):
    """(0.1.43) スティックが「上」か (出入りの操作用)。"""
    if math.hypot(x, y) < CONFIG_GESTURE_MIN:
        return False
    return abs(math.degrees(math.atan2(x, y))) <= CONFIG_GESTURE_ANGLE_DEG


class ConfigGesture(object):
    """(0.1.43) 両スティックを上に保つ操作。state = 'idle' / 'hold' (候補、進み具合あり) / 'wait' (中央に戻るのを待つ)。"""

    def __init__(self):
        self.state = 'idle'
        self.t0 = 0.0

    @property
    def frozen(self):
        return self.state != 'idle'

    def progress(self, now):
        if self.state != 'hold':
            return 0.0
        return max(0.0, min(1.0, (now - self.t0) / max(0.01, CONFIG_GESTURE_SEC)))

    def frame(self, lx, ly, rx, ry, now, allowed=True):
        """毎フレーム。成り立ったら 'toggle' を返す。"""
        both = allowed and stick_is_up(lx, ly) and stick_is_up(rx, ry)
        if self.state == 'idle':
            if both:
                self.state, self.t0 = 'hold', now
            return None
        if self.state == 'hold':
            if not both:
                self.state = 'wait'
                print("[Config] 出入りの操作を取り消しました (途中で離した)")
                return None
            if now - self.t0 >= CONFIG_GESTURE_SEC:
                self.state = 'wait'
                return 'toggle'
            return None
        if math.hypot(lx, ly) < PANEL_STICK_RELEASE and math.hypot(rx, ry) < PANEL_STICK_RELEASE:
            self.state = 'idle'
        return None


class ConfigPanelState(PanelState):
    """(0.1.43) コンフィグのパネル。8 項目固定 (01 の 3.2)。書いていない番号はエラーではなく、ただの空き (NONE)。"""

    def slot_count(self):
        return 8

    def slot_kind(self, slot):
        if len(self.stack) > 1 and slot == PANEL_BACK_SLOT:
            return 'back'
        row = self.table().get(slot)
        if row is None:
            return 'none'
        return PanelState.slot_kind(self, slot)


CONFIG_CHOICES = {
    'hud.mode': ['fakefar', 'far', 'plate'],
    'throttle.mode': list(THROTTLE_MODES),
    'brake.method': list(BRAKE_METHODS),
    'cruise.adjust': list(CRUISE_ADJUSTS),
    'debug.keys': [False, True],
    'view.ref': list(VIEW_REFS),       # 0.1.47
    'panel.bg_shape': ['circle', 'square', 'none'],   # 0.1.52
    'panel.tilt_exec': ['centre', 'threshold'],       # 0.1.54
    'panel.slide_exec': [False, True],
    'panel.select_shape': ['straight', 'arc'],
    'panel.select_mark': ['sector', 'arrow', 'both'],  # 0.1.61
    'panel.inner_ring': [False, True],
    'panel.stick_dot': [False, True],
    'config.exec': ['flick', 'hold'],                 # 0.1.55
}
CONFIG_NUMBERS = {   # 名前: (小さい刻み, 大きい刻み, 下限, 上限, 見せ方)
    'hud.up_m': (0.001, 0.005, -0.3, 0.3, 'cm'),       # 0.1.61: HUD (覗く窓と板) の上下。右パネルで 1 mm / 5 mm (ユーザー 2026-12-05)
    'stick.anti_deadzone_x': (0.01, 0.05, 0.0, 0.5, 'pct'),
    'stick.anti_deadzone_y': (0.01, 0.05, 0.0, 0.5, 'pct'),
    'stick.anti_deadzone_z': (0.01, 0.05, 0.0, 0.5, 'pct'),
    'throttle.anti_deadzone': (0.01, 0.05, 0.0, 0.5, 'pct'),
    'stick.adz_buffer': (0.005, 0.02, 0.0, 0.2, 'pct1'),
    'stick.deadzone_x': (0.01, 0.05, 0.0, 0.5, 'pct'),          # 0.1.47
    'stick.deadzone_y': (0.01, 0.05, 0.0, 0.5, 'pct'),
    'stick.deadzone_z': (0.01, 0.05, 0.0, 0.5, 'pct'),
    'stick.ramp_min_x': (0.01, 0.05, 0.0, 0.5, 'pct'),          # 0.1.49
    'stick.ramp_min_y': (0.01, 0.05, 0.0, 0.5, 'pct'),
    'stick.ramp_max_x': (0.01, 0.05, 0.5, 1.0, 'pct'),
    'stick.ramp_max_y': (0.01, 0.05, 0.5, 1.0, 'pct'),
    'stick.max_angle_x': (1.0, 5.0, 10.0, 120.0, 'deg'),        # 0.1.50
    'throttle.sensitivity': (0.1, 0.5, 0.3, 5.0, 'num'),         # 0.1.52
    'cruise.travel_cut': (5.0, 20.0, 0.0, 90.0, 'pctn'),
    'cruise.travel_cut_center': (5.0, 20.0, 0.0, 90.0, 'pctn'),
    'panel.bg_alpha': (0.05, 0.20, 0.0, 1.0, 'pct'),
    'panel.tilt_deg': (5.0, 15.0, -30.0, 80.0, 'deg'),
    'panel.side_offset_m': (0.005, 0.02, 0.0, 0.5, 'cm'),
    'hud.window_scale': (0.02, 0.1, 0.3, 1.5, 'pct'),          # 0.1.60
    'hud.window_width_scale': (0.02, 0.1, 0.3, 2.0, 'pct'),
    'panel.below_gap_m': (0.005, 0.02, -0.3, 0.5, 'cm'),
    'panel.width_m': (0.01, 0.04, 0.05, 0.5, 'cm'),             # 0.1.61
    'panel.text_scale': (0.05, 0.2, 0.5, 2.0, 'pct'),
    'panel.arrow_scale': (0.05, 0.2, 0.2, 2.0, 'pct'),
    'panel.aspect': (0.05, 0.2, 1.0, 2.0, 'num'),
    'stick.max_angle_y': (1.0, 5.0, 10.0, 120.0, 'deg'),
    'stick.max_angle_z': (1.0, 5.0, 10.0, 120.0, 'deg'),
    'throttle.accel_threshold': (0.002, 0.01, 0.0, 0.2, 'num3'),   # 0.1.47
    'brake.max': (0.05, 0.20, 0.0, 1.0, 'pct'),
    'brake.curve': (0.1, 0.5, 0.2, 5.0, 'num'),
    'brake.smooth_sec': (0.02, 0.10, 0.0, 1.0, 'sec'),
    'panel.tilt_exec_min': (0.01, 0.05, 0.5, 0.98, 'pct'),       # 0.1.54
    'panel.rearm_margin': (0.01, 0.05, 0.0, 0.2, 'pct'),
    'config.flick_min': (0.01, 0.05, 0.5, 1.0, 'pct'),
    'config.flick_back': (0.01, 0.05, 0.3, 0.95, 'pct'),
    'panel.stick_deadzone': (0.01, 0.05, 0.2, 0.95, 'pct'),     # 0.1.55
    'panel.stick_release': (0.01, 0.05, 0.1, 0.9, 'pct'),
    'config.flick_return_sec': (0.01, 0.05, 0.05, 1.0, 'sec'),
    'panel.select_alpha': (0.05, 0.20, 0.0, 1.0, 'pct'),
}
CONFIG_LABELS = {'hud.window_scale': 'WIN SIZE', 'hud.window_width_scale': 'WIN WIDTH',     # 0.1.60
                 'hud.up_m': 'HUD HEIGHT',                                                  # 0.1.61
                 'hud.mode': 'HUD MODE', 'throttle.mode': 'THR MODE', 'brake.method': 'BRAKE TYPE', 'brake.max': 'BRAKE MAX',
                 'brake.curve': 'BRAKE CURVE', 'brake.smooth_sec': 'BRAKE SMOOTH', 'cruise.adjust': 'CRUISE ADJ',
                 'stick.anti_deadzone_x': 'ADZ ROLL', 'stick.anti_deadzone_y': 'ADZ PITCH', 'stick.anti_deadzone_z': 'ADZ YAW',
                 'throttle.anti_deadzone': 'ADZ THR', 'stick.adz_buffer': 'ADZ BUFFER', 'debug.keys': 'KEYS',
                 'stick.deadzone_x': 'DZ ROLL', 'stick.deadzone_y': 'DZ PITCH', 'stick.deadzone_z': 'DZ YAW', 'throttle.accel_threshold': 'THR PUSH', 'view.ref': 'VIEW REF',
                 'stick.ramp_min_x': 'RMIN ROLL', 'stick.ramp_min_y': 'RMIN PITCH',   # 0.1.49
                 'stick.ramp_max_x': 'RMAX ROLL', 'stick.ramp_max_y': 'RMAX PITCH',
                 'stick.max_angle_x': 'ANG ROLL', 'stick.max_angle_y': 'ANG PITCH', 'stick.max_angle_z': 'ANG YAW',   # 0.1.50
                 'throttle.sensitivity': 'THR SENS', 'cruise.travel_cut': 'CRUISE CUT', 'cruise.travel_cut_center': 'C CRUISE CUT',   # 0.1.52
                 'panel.bg_alpha': 'PNL ALPHA', 'panel.bg_shape': 'PNL SHAPE', 'panel.tilt_deg': 'PNL TILT',
                 'panel.side_offset_m': 'PNL SIDE', 'panel.below_gap_m': 'PNL GAP',
                 'panel.width_m': 'PNL WIDTH', 'panel.text_scale': 'TEXT SIZE',     # 0.1.61
                 'panel.select_mark': 'SEL MARK', 'panel.arrow_scale': 'ARROW SIZE', 'panel.inner_ring': 'INNER RING',
                 'panel.stick_dot': 'STICK DOT', 'panel.aspect': 'PNL ASPECT',
                 'panel.tilt_exec': 'TILT EXEC', 'panel.tilt_exec_min': 'EXEC AT', 'panel.rearm_margin': 'REARM',   # 0.1.54
                 'panel.slide_exec': 'SLIDE EXEC', 'config.flick_min': 'FLICK AT', 'config.flick_back': 'FLICK BACK',
                 'panel.select_shape': 'SEL SHAPE',
                 'panel.stick_deadzone': 'SELECT AT', 'panel.stick_release': 'RELEASE AT', 'config.exec': 'CFG EXEC',   # 0.1.55
                 'config.flick_return_sec': 'FLICK TIME', 'panel.select_alpha': 'SEL ALPHA'}


def config_value_text(key, v):
    if v is None:
        return '-'
    if isinstance(v, bool):
        return 'ON' if v else 'OFF'
    spec = CONFIG_NUMBERS.get(key)
    if spec:
        if spec[4] == 'pct':
            return '{:.0f}%'.format(float(v) * 100)
        if spec[4] == 'pct1':
            return '{:.1f}%'.format(float(v) * 100)
        if spec[4] == 'sec':
            return '{:.2f}S'.format(float(v))
        if spec[4] == 'deg':
            return '{:.0f} DEG'.format(float(v))           # 0.1.50
        if spec[4] == 'pctn':
            return '{:.0f}%'.format(float(v))              # 0.1.52: 値そのものが %
        if spec[4] == 'cm':
            return '{:.1f} CM'.format(float(v) * 100)      # 0.1.52: 値は m
        if spec[4] == 'num3':
            return '{:.3f}'.format(float(v))
        return '{:.1f}'.format(float(v))
    return str(v).upper()


def config_menu_folders(profiles, has_prev):
    """(0.1.43) コンフィグメニューの中身 (プログラムが持つ。プロファイルの JSON には書かない)。"""
    f = {
        'config': {
            '1': {'label': 'GAME', 'act': 'exit'},      # 0.1.45: ルートの 1 = ゲームに戻る (ユーザーの指示 2026-11-23)
            '2': {'label': 'HUD MODE', 'cfg': 'hud.mode'},
            '3': {'label': 'PROFILE', 'folder': 'profile'},
            '4': {'label': 'THROTTLE', 'folder': 'throttle'},
            '5': {'label': 'POSITION', 'folder': 'position'},
            '6': {'label': 'LOG', 'folder': 'log'},
            '7': {'label': 'STICK', 'folder': 'stick'},
            '8': {'label': 'DEBUG', 'folder': 'debug'},
        },
        # (0.1.52) メニューを整理した (ユーザー 2026-12-01: 階層を深くして、合う設定をフォルダにまとめる)。下の階層の 1 = 戻る。
        'stick': {
            '2': {'label': 'ADZ', 'folder': 'adz'},                              # 0.1.45
            '3': {'label': 'DEADZONE', 'folder': 'deadzone'},                    # 0.1.47
            '4': {'label': 'RAMP', 'folder': 'ramp'},                            # 0.1.49
            '5': {'label': 'ANGLE', 'folder': 'angle'},                          # 0.1.50
            '6': {'label': 'PNL EXEC', 'folder': 'panelexec'},                   # 0.1.54
        },
        'panelexec': {                                  # 0.1.54: パネルの実行の閾値 (右パネルの倒し実行とコンフィグの flick)
            '2': {'label': 'TILT EXEC', 'cfg': 'panel.tilt_exec'},
            '3': {'label': 'EXEC AT', 'cfg': 'panel.tilt_exec_min'},
            '4': {'label': 'REARM', 'cfg': 'panel.rearm_margin'},
            '5': {'label': 'SLIDE EXEC', 'cfg': 'panel.slide_exec'},
            '6': {'label': 'FLICK AT', 'cfg': 'config.flick_min'},
            '7': {'label': 'FLICK BACK', 'cfg': 'config.flick_back'},
            '8': {'label': 'MORE', 'folder': 'panelexec2'},                      # 0.1.55
        },
        'panelexec2': {                                 # 0.1.55: 選び始めと戻り、コンフィグの実行の方式
            '2': {'label': 'SELECT AT', 'cfg': 'panel.stick_deadzone'},
            '3': {'label': 'RELEASE AT', 'cfg': 'panel.stick_release'},
            '4': {'label': 'CFG EXEC', 'cfg': 'config.exec'},
            '5': {'label': 'FLICK TIME', 'cfg': 'config.flick_return_sec'},
        },
        'adz': {                                        # アンチデッドゾーン (ゲーム側のデッドゾーンを打ち消す)
            '2': {'label': 'ADZ ROLL', 'cfg': 'stick.anti_deadzone_x'},
            '3': {'label': 'ADZ PITCH', 'cfg': 'stick.anti_deadzone_y'},
            '4': {'label': 'ADZ YAW', 'cfg': 'stick.anti_deadzone_z'},
            '5': {'label': 'ADZ BUFFER', 'cfg': 'stick.adz_buffer'},
        },
        'deadzone': {                                   # デッドゾーン (中央付近を 0 にする)
            '2': {'label': 'DZ ROLL', 'cfg': 'stick.deadzone_x'},
            '3': {'label': 'DZ PITCH', 'cfg': 'stick.deadzone_y'},
            '4': {'label': 'DZ YAW', 'cfg': 'stick.deadzone_z'},
        },
        'ramp': {                                       # 出力ランプ (ロールとピッチ)
            '2': {'label': 'RMIN ROLL', 'cfg': 'stick.ramp_min_x'},
            '3': {'label': 'RMIN PITCH', 'cfg': 'stick.ramp_min_y'},
            '4': {'label': 'RMAX ROLL', 'cfg': 'stick.ramp_max_x'},
            '5': {'label': 'RMAX PITCH', 'cfg': 'stick.ramp_max_y'},
        },
        'angle': {                                      # 角度の範囲 (この角度で出力が端)
            '2': {'label': 'ANG ROLL', 'cfg': 'stick.max_angle_x'},
            '3': {'label': 'ANG PITCH', 'cfg': 'stick.max_angle_y'},
            '4': {'label': 'ANG YAW', 'cfg': 'stick.max_angle_z'},
        },
        'throttle': {
            '2': {'label': 'THR MODE', 'cfg': 'throttle.mode'},
            '3': {'label': 'THR SENS', 'cfg': 'throttle.sensitivity'},           # 0.1.52
            '4': {'label': 'BRAKE', 'folder': 'brake'},
            '5': {'label': 'CRUISE', 'folder': 'cruise'},
            '6': {'label': 'ADZ THR', 'cfg': 'throttle.anti_deadzone'},          # 0.1.52: STICK から移した
            '7': {'label': 'THR PUSH', 'cfg': 'throttle.accel_threshold'},
        },
        'brake': {
            '2': {'label': 'BRAKE TYPE', 'cfg': 'brake.method'},
            '3': {'label': 'BRAKE MAX', 'cfg': 'brake.max'},
            '4': {'label': 'BRAKE CURVE', 'cfg': 'brake.curve'},
            '5': {'label': 'BRAKE SMOOTH', 'cfg': 'brake.smooth_sec'},
        },
        'cruise': {
            '2': {'label': 'CRUISE ADJ', 'cfg': 'cruise.adjust'},
            '3': {'label': 'CRUISE CUT', 'cfg': 'cruise.travel_cut'},            # 0.1.52
            '4': {'label': 'C CRUISE CUT', 'cfg': 'cruise.travel_cut_center'},
        },
        'position': {
            '2': ({'label': 'RECENTER', 'act': 'cmd', 'cmd': 'hud_recenter'} if HUD_RECENTER_ENABLED
                  else {'label': 'POS RESET', 'act': 'cmd', 'cmd': 'hud_position_reset'}),   # 0.1.61: RECENTER は既定で使わない
            '3': {'label': 'HUD', 'folder': 'hudpos'},
            '4': {'label': 'PANEL', 'folder': 'panelpos'},                       # 0.1.52
            '5': {'label': 'VIEW REF', 'cfg': 'view.ref'},                       # 0.1.47
            '6': {'label': 'PNL SIZE', 'folder': 'panelsize'},                   # 0.1.61
        },
        'panelsize': {                                  # 0.1.61: パネルの大きさと文字の大きさ
            '2': {'label': 'PNL WIDTH', 'cfg': 'panel.width_m'},
            '3': {'label': 'TEXT SIZE', 'cfg': 'panel.text_scale'},
            '4': {'label': 'SEL MARK', 'cfg': 'panel.select_mark'},
            '5': {'label': 'ARROW SIZE', 'cfg': 'panel.arrow_scale'},
            '6': {'label': 'INNER RING', 'cfg': 'panel.inner_ring'},
            '7': {'label': 'STICK DOT', 'cfg': 'panel.stick_dot'},
            '8': {'label': 'PNL ASPECT', 'cfg': 'panel.aspect'},
        },
        'hudpos': {
            '2': {'label': 'HUD UP', 'act': 'cmd', 'cmd': 'hud_center_up'},
            '3': {'label': 'HUD DOWN', 'act': 'cmd', 'cmd': 'hud_center_down'},
            '4': {'label': 'HUD CENTER', 'act': 'cmd', 'cmd': 'hud_center_toggle'},
            '5': {'label': 'POS RESET', 'act': 'cmd', 'cmd': 'hud_position_reset'},  # 0.1.47: 保存した HUD の位置を消す
            '6': {'label': 'WIN SIZE', 'cfg': 'hud.window_scale'},              # 0.1.60: 覗く窓の大きさ (全体)
            '7': {'label': 'WIN WIDTH', 'cfg': 'hud.window_width_scale'},       # 0.1.60: 覗く窓の横幅
            '8': {'label': 'HUD HEIGHT', 'cfg': 'hud.up_m'},                    # 0.1.61: 上下を右パネルで細かく (1 mm / 5 mm)
        },
        'panelpos': {                                   # 0.1.52: パネルの置き場所と見た目
            '2': {'label': 'PNL TILT', 'cfg': 'panel.tilt_deg'},
            '3': {'label': 'PNL SIDE', 'cfg': 'panel.side_offset_m'},
            '4': {'label': 'PNL GAP', 'cfg': 'panel.below_gap_m'},
            '5': {'label': 'PNL ALPHA', 'cfg': 'panel.bg_alpha'},
            '6': {'label': 'PNL SHAPE', 'cfg': 'panel.bg_shape'},
            '7': {'label': 'SEL SHAPE', 'cfg': 'panel.select_shape'},            # 0.1.54
            '8': {'label': 'SEL ALPHA', 'cfg': 'panel.select_alpha'},            # 0.1.55
        },
        'log': {
            '2': {'label': 'LOG SIZE', 'act': 'cmd', 'cmd': 'hud_log_cycle'},
            '3': {'label': 'LOG CLEAR', 'act': 'cmd', 'cmd': 'hud_log_clear'},
            '4': {'label': 'VERSION', 'act': 'cmd', 'cmd': 'version'},
            '5': {'label': 'KEYS', 'cfg': 'debug.keys'},          # 0.1.45
            '6': {'label': 'BTN LOG', 'act': 'cmd', 'cmd': 'button_log'},
            '7': {'label': 'HUD DBG', 'act': 'cmd', 'cmd': 'hud_debug_rows'},   # 0.1.46
        },
        'debug': {
            '2': {'label': 'STATS', 'act': 'cmd', 'cmd': 'hud_stats'},
            '3': {'label': 'DIAG', 'act': 'cmd', 'cmd': 'hud_diagnose'},
            '4': {'label': 'BUS', 'act': 'cmd', 'cmd': 'bus_status'},
            '5': {'label': 'DRIVE', 'act': 'cmd', 'cmd': 'drive_status'},
            '6': {'label': 'TRG TEST', 'act': 'cmd', 'cmd': 'trigger_test'},
            '7': {'label': 'PIVOT', 'act': 'cmd', 'cmd': 'pivot_calibration'},
            '8': {'label': 'DPAD', 'act': 'cmd', 'cmd': 'dpad_debug'},
        },
    }
    items = []
    if has_prev:
        items.append({'label': 'PREV', 'act': 'profile_prev'})
    for name in profiles:
        items.append({'label': os.path.splitext(name)[0].replace('_', ' ').upper(), 'act': 'profile', 'file': name})
    page, k = 'profile', 1
    while True:
        table = {}
        chunk, items = items[:6], items[6:]
        for i, it in enumerate(chunk):
            table[str(i + 2)] = it
        if items:
            k += 1
            nxt = 'profile{}'.format(k)
            if len(items) == 1:
                table['8'] = items.pop(0)          # 1 つだけ余ったら 8 番に置く (次の階層を作らない)
                f[page] = table
                break
            table['8'] = {'label': 'NEXT', 'folder': nxt}
            f[page] = table
            page = nxt
            continue
        f[page] = table
        break
    return f


class ConfigMode(object):
    """(0.1.43) コンフィグモード (上の説明)。Joystick が 1 つ持つ。owner = Joystick。"""

    def __init__(self, owner):
        self.owner = owner
        self.active = False
        self.gesture = ConfigGesture()
        self.left = None
        self.right = None             # 補助のパネル (無ければ None)
        self._right_for = None        # 補助が何の項目のためか (スロットの道)
        self._undo = {}               # 項目を選んだときの値 (元に戻す用)
        self._tilt = {}               # 'left' / 'right' -> [スロット, 倒した時刻, 実行したか]
        self._trg = {'left': False, 'right': False}
        self.prev_profile = None      # 直前のプロファイルのファイル名 (PREV)
        self._message = ''

    # --- 出入り ---
    def toggle(self):
        if self.active:
            self.exit()
        else:
            self.enter()

    def enter(self):
        js = self.owner
        inp = js.inputs
        if inp is None:
            print("[Config] InputLayer が無いのでコンフィグモードに入れません")
            return
        inp.release_panel_buttons()
        inp.release_all()
        inp.config_mode = True
        self.active = True
        self._build_left(keep=True)
        self._trg = {'left': True, 'right': True}   # 入ったときに押していたトリガーは、一度離すまで使わない
        self._tilt = {}
        print("[Config] コンフィグモードに入りました (ゲームへの出力を止めます。両スティックを上に {:.1f} 秒で戻る)".format(CONFIG_GESTURE_SEC))

    def exit(self):
        js = self.owner
        self.active = False
        self.right = None
        self._right_for = None
        if js.inputs is not None:
            js.inputs.config_mode = False
        for t in (getattr(js, 'throttle_z', None), getattr(js, 'throttle_y', None), getattr(js, 'throttle_x', None)):
            if t is not None:
                t.throttle_relative_zeroed = False       # つかみ直しの基準を合わせ直す (軸が跳ばないように)
        print("[Config] ゲームのパネルに戻りました")

    # --- パネル ---
    def _build_left(self, keep=True):
        names = list_input_profiles()
        folders = config_menu_folders(names, self.prev_profile is not None)
        old = self.left
        self.left = ConfigPanelState('config', {'root': 'config', 'folders': folders})
        if keep and old is not None and all(s in folders for s in old.stack):
            self.left.stack = list(old.stack)
            self.left.selected = old.selected if old.selected in folders.get(old.stack[-1], {}) else None
        self._sync_right()

    def panels(self):
        out = {'left_game': self.left}
        if self.right is not None:
            out['right_game'] = self.right
        return out

    def _left_row(self):
        ps = self.left
        if ps is None or ps.selected is None or ps.slot_kind(ps.selected) != 'item':
            return None
        return ps.table().get(ps.selected)

    def _sync_right(self):
        """左で選んでいる項目に合わせて補助のパネルを作り直す。"""
        row = self._left_row()
        key = row.get('cfg') if row else None
        path = (tuple(self.left.stack), self.left.selected) if self.left else None
        if key is None:
            self.right, self._right_for = None, None
            return
        if path != self._right_for:
            self._undo[key] = self.get_value(key)
        self._right_for = path
        v = self.get_value(key)
        items = {}
        if key in CONFIG_CHOICES:
            for i, c in enumerate(CONFIG_CHOICES[key][:8]):
                items[str(i + 1)] = {'label': config_value_text(key, c), 'set': c}
        else:
            small, big = CONFIG_NUMBERS[key][0], CONFIG_NUMBERS[key][1]
            kind = CONFIG_NUMBERS[key][4]
            fmt = ((lambda d: '{:+.0f}%'.format(d * 100)) if kind == 'pct' else
                   (lambda d: '{:+.1f}%'.format(d * 100)) if kind == 'pct1' else
                   (lambda d: '{:+.3f}'.format(d)) if kind == 'num3' else
                   (lambda d: '{:+.0f}'.format(d)) if kind in ('deg', 'pctn') else              # 0.1.52
                   (lambda d: '{:+.1f}CM'.format(d * 100)) if kind == 'cm' else (lambda d: '{:+.2f}'.format(d)))
            items = {'1': {'label': fmt(small), 'step': small}, '2': {'label': fmt(-small), 'step': -small},
                     '3': {'label': fmt(big), 'step': big}, '4': {'label': fmt(-big), 'step': -big},
                     '5': {'label': 'DEFAULT', 'reset': True}, '6': {'label': 'UNDO', 'undo': True}}
        title = '{} {}'.format(CONFIG_LABELS.get(key, key), config_value_text(key, v))
        old_sel = self.right.selected if self.right is not None else None
        self.right = ConfigPanelState('config_right', {'root': title, 'folders': {title: items}, 'latch': False})
        self.right.selected = old_sel if old_sel in items else None

    # --- 値 ---
    def get_value(self, key):
        js = self.owner
        if key == 'hud.mode':
            return getattr(js.hud, 'mode', None) if js.hud is not None else None
        if key == 'debug.keys':
            return js.debug_keys_on()
        if key == 'hud.up_m':                       # 0.1.61: HUD の今の中心 (EYE / LOW) の上下 [m]
            return round(float(js.hud._center_adj[js.hud.center][1]), 4) if js.hud is not None else None
        a = js.assist
        return a.cfg.get(key) if a is not None else None

    def _default_value(self, key):
        js = self.owner
        if key == 'hud.mode':
            return load_user_settings(None).get('hud.mode') or HUD_DEPTH_MODE   # 0.1.55: プロファイルに無いときの値
        if key == 'debug.keys':
            return DEBUG_KEYS_ENABLED
        if key == 'hud.up_m':                       # [CONFIG] の今の中心の上下 (HUD_CENTER_EYE / LOW_ADJUST_M の [1])
            c = js.hud.center if js.hud is not None else 'eye'
            return round(float((HUD_CENTER_EYE_ADJUST_M if c == 'eye' else HUD_CENTER_LOW_ADJUST_M)[1]), 4)
        base = js.inputs.settings_base if js.inputs is not None else {}
        for k, cname, kind, lo, hi, choices in DRIVE_ASSIST_SETTINGS:
            if k == key:
                return _assist_setting(base, key, globals()[cname], kind, lo, hi, choices)
        return None

    def set_value(self, key, v, reset=False):
        js = self.owner
        old = self.get_value(key)
        if key == 'hud.mode':
            if js.hud is None or not js.hud.set_mode(v):
                print("[Config] HUD MODE を {} にできません".format(config_value_text(key, v)))
                return
            prof = js.inputs.profile_path if js.inputs is not None else None
            path = save_user_setting(key, v, prof, remove=reset)       # 0.1.55: プロファイルごと (プロファイルが無ければ全体)
            if js.inputs is not None:
                if reset:
                    js.inputs.settings.pop(key, None)
                else:
                    js.inputs.settings[key] = v
        elif key == 'hud.up_m':                     # 0.1.61: 窓と板をいっしょに上下 (HUD UP / DOWN と同じ。users/ に保存)
            if js.hud is None:
                return
            js.hud.nudge_center(float(v) - float(old or 0.0))      # 保存は nudge_center (hud.position、プロファイルごと)
            print("[Config] HUD HEIGHT {} → {}{}".format(config_value_text(key, old), config_value_text(key, v), ' (既定)' if reset else ''))
            self._sync_right()
            return
        elif key == 'debug.keys':
            js._debug_keys = bool(v)
            js._keys_off_said = False
            path = save_user_setting(key, bool(v), None, remove=reset)
        else:
            prof = js.inputs.profile_path if js.inputs is not None else None
            path = save_user_setting(key, v, prof, remove=reset) if prof else None
            if key == 'throttle.mode':
                js.input_profile_load(os.path.basename(prof), keep_prev=True)   # 元の軸の割り当てを戻すため読み直す
                js.inputs.config_mode = True
            elif js.assist is not None:
                js.assist.cfg[key] = v
                js.assist._item_cache = {}
                js.assist.brake_cfg = js.assist.cfg
        print("[Config] {} {} → {}{} ({})".format(CONFIG_LABELS.get(key, key), config_value_text(key, old), config_value_text(key, v),
                                                   ' (既定)' if reset else '',
                                                   ('{} に保存'.format(os.path.relpath(path, os.path.dirname(USERS_DIR)))) if path else '保存できなかった'))
        self._sync_right()

    def _apply_right(self, row, key):
        v = self.get_value(key)
        if 'set' in row:
            self.set_value(key, row['set'])
        elif row.get('reset'):
            self.set_value(key, self._default_value(key), reset=True)
        elif row.get('undo'):
            if key in self._undo:
                self.set_value(key, self._undo[key])
        elif 'step' in row and v is not None:
            small, big, lo, hi, _ = CONFIG_NUMBERS[key]
            nv = round(max(lo, min(hi, float(v) + float(row['step']))), 4)
            if nv != v:
                self.set_value(key, nv)

    def _run_left(self):
        js = self.owner
        ps = self.left
        slot = ps.selected
        kind = ps.slot_kind(slot) if slot else 'none'
        if kind in ('folder', 'back'):
            self._move(ps)
            return
        row = self._left_row()
        if row is None:
            return
        key = row.get('cfg')
        act = row.get('act')
        if key in CONFIG_CHOICES:
            ch = CONFIG_CHOICES[key]
            v = self.get_value(key)
            self.set_value(key, ch[(ch.index(v) + 1) % len(ch)] if v in ch else ch[0])
        elif key is not None:
            print("[Config] {}: 右スティックで値を変えます".format(row.get('label')))
        elif act == 'exit':
            self.gesture.state = 'wait'
            self.exit()
        elif act == 'cmd':
            print("[Config] 実行 {} ({})".format(row.get('label'), row.get('cmd')))
            js.debug_command(row.get('cmd'))
        elif act in ('profile', 'profile_prev'):
            name = self.prev_profile if act == 'profile_prev' else row.get('file')
            if name:
                js.input_profile_load(name)
                if js.inputs is not None:
                    js.inputs.config_mode = True
                self._build_left(keep=True)

    def reset_tilt(self):
        """(0.1.45) 出入りの操作の間は、倒しの記録を捨てる (戻した動きを「素早く戻した」と取り違えないように)。"""
        self._tilt = {}

    def _exec_slot(self, hand, ps, slot):
        """(0.1.45) スティックの操作でスロットを実行する。左 = フォルダ・戻る・項目 (トリガーと同じ)、右 = 値を変える。"""
        if ps.selected != slot:
            ps.select(slot)
        if hand == 'left':
            if ps.slot_kind(slot) in ('folder', 'back'):
                self._move(ps)
            elif ps.table().get(slot, {}).get('cfg') is not None:
                pass        # 0.1.60: 値を持つ項目 (右に補助のパネルが出る) は、倒しでは選ぶだけ。値は右スティックで変える。
                            #   0.1.59 までは倒しきって戻すと _run_left が値を 1 つ進めていた (HUD MODE が PLATE → FAKEFAR に戻る、ユーザーの報告 2026-12-03)。
                            #   左トリガーの半押しでは、今までどおり 1 つ進む。
            elif assist_cfg(self.owner, 'config.exec', CONFIG_EXEC) == 'flick':     # 0.1.55: 設定で変えられる
                self._run_left()
            return
        row = ps.table().get(slot)
        key = self._left_row().get('cfg') if self._left_row() else None
        if row is not None and key is not None:
            self._apply_right(row, key)

    def _move(self, ps):
        kind, what = ps.execute()
        if kind == 'enter':
            print("[Config] フォルダ '{}' に入る".format(what))
        elif kind == 'back':
            print("[Config] 戻る (今 '{}')".format(ps.stack[-1]))
        self._sync_right()

    # --- 毎フレーム ---
    def frame(self, lx, ly, rx, ry, now):
        js = self.owner
        inp = js.inputs
        if inp is None or self.left is None:
            return
        # 左右: 倒して選ぶ。CONFIG_EXEC = 'flick' なら倒しきって素早く戻したとき、'hold' なら倒したまま待ったときに実行
        f_min = float(assist_cfg(js, 'config.flick_min', CONFIG_FLICK_MIN))      # 0.1.54: プロファイル / コンフィグで変えられる
        f_back = min(float(assist_cfg(js, 'config.flick_back', CONFIG_FLICK_BACK)), f_min - 0.01)   # 戻しは倒しきりより内側
        mode = assist_cfg(js, 'config.exec', CONFIG_EXEC)                         # 0.1.55
        f_sec = float(assist_cfg(js, 'config.flick_return_sec', CONFIG_FLICK_RETURN_SEC))
        p_dead = float(assist_cfg(js, 'panel.stick_deadzone', PANEL_STICK_DEADZONE))
        p_release = min(float(assist_cfg(js, 'panel.stick_release', PANEL_STICK_RELEASE)), p_dead)
        for hand, ps, x, y in (('left', self.left, lx, ly), ('right', self.right, rx, ry)):
            t = self._tilt.get(hand)        # [スロット, 倒した時刻, 実行したか, 最後に倒しきっていた時刻] (0.1.53: スロット None = フォルダを移った後)
            if ps is None:
                self._tilt[hand] = None
                continue
            dz = p_release if t else p_dead
            slot = panel_slot_from_stick(x, y, 8, dz)
            if slot is None:
                if (t is not None and mode == 'flick' and not t[2] and t[3] is not None
                        and now - t[3] <= f_sec):
                    self._exec_slot(hand, ps, t[0])     # 倒しきって素早く戻した
                self._tilt[hand] = None
                if hand == 'right' and ps.selected is not None:
                    ps.selected = None                  # 補助は戻すと消える
                continue
            if t is not None and t[0] is None:
                continue                                # 0.1.53: フォルダを移った後は、中央に戻すまで選ばない
            if not ps.selectable(slot):
                continue
            mag = math.hypot(x, y)
            full = mag >= f_min
            if t is None or t[0] != slot:
                self._tilt[hand] = [slot, now, False, now if full else None]
                if ps.selected != slot:
                    ps.select(slot)
                    if hand == 'left':
                        self._sync_right()
                continue
            if full:
                t[3] = now
            elif (mode == 'flick' and t[3] is not None and mag < f_back
                    and now - t[3] <= f_sec):
                moved = hand == 'left' and ps.slot_kind(slot) in ('folder', 'back')
                self._exec_slot(hand, ps, slot)         # 0.1.53: 少し戻しただけで実行 (中央まで戻さなくてよい)
                if moved:
                    self._tilt[hand] = [None, now, True, None]
                else:
                    t[3] = None                         # 再装填: もう一度倒しきると、また実行できる
                continue
            if mode != 'hold' or t[2] or now - t[1] < CONFIG_TILT_CONFIRM_SEC:
                continue
            t[2] = True
            self._exec_slot(hand, ps, slot)
        # 左トリガーの半押し = 左の項目を実行
        for hand in ('left', 'right'):
            on = bool(inp.values.get(hand + '.trigger_half'))
            if on and not self._trg[hand] and hand == 'left':
                self._run_left()
            self._trg[hand] = on

    def hud_text(self, now):
        if self.gesture.state == 'hold':
            return '{} CONFIG {:.0f}%'.format('EXIT' if self.active else 'ENTER', self.gesture.progress(now) * 100)
        if not self.active:
            return ''
        row = self._left_row()
        key = row.get('cfg') if row else None
        if key:
            # 0.1.60: 頭の 'CONFIG' を外した (段はクロスヘアの下。幅を詰める)
            return '{} {}'.format(CONFIG_LABELS.get(key, key), config_value_text(key, self.get_value(key)))
        return 'CONFIG'


# ==============================================================================
# メイン Joystick クラス
# ==============================================================================
# ==============================================================================
# パネルの描画 PanelOverlay  (0.1.36、段階 4)
# ==============================================================================
# ■ 決まり (正本は非公開の作業メモの「01 の 3.1・3.2」)
#   - 左右のパネルは、HUD とは別のオーバーレイ。奥行き表示 (fakefar) なしで単純に描く (01 の 3.1)。
#     置き場所は HUD と同じ座席の空間 (TrackingUniverseSeated) で、HUD の窓の下 (自動)。位置と大きさは [CONFIG]。
#   - 絵は主スレッドが PIL で描き、変わったとき (階層・選び・十字キーモード・位置) だけ HUD に渡す。
#     (0.1.37) HUD の描画スレッドが GL のテクスチャに上げて setOverlayTexture で渡す (HudPlateOverlay.panel_request)。
#     HUD が無いとき (HUD を作れなかったとき) はパネルも出ない。
#   - 配置は Q19: n 等分、1 番が真上、時計回り。境目の線の長さ・中心の円・文字までの距離は n によらず固定 (Q23)。
#   - (0.1.47) 丸い線は描かず (PANEL_RINGS)、境目の斜線は両端を少し削る (PANEL_DIVIDER_TRIM)。選んでいる扇形は暗い緑で塗る。
#   - 選んでいる項目の扇形を薄く塗る。書いていない番号 (エラーの NONE) は赤紫、NONE と REST は薄い色 (Q25、Q29-1)。
#   - 上に今の階層 (パンくず) を出す。オンの項目の短いバー (Q23) は、項目のオン / オフをまだ持っていないので後で。
#   - 十字キーモードの間、右パネルは動かない。隠すかは PANEL_HIDE_RIGHT_IN_POV (0.1.40 から既定は隠さない)。
PANEL_DRAW_ENABLED = True                  # [CONFIG] (0.1.36) パネルを描く (False = 描かない。HUD の dbg_pnl の段だけ)
PANEL_OVERLAY_POS = None                   # [CONFIG] (0.1.36) パネルの中心 {'left_game': (x, y, z), 'right_game': (x, y, z)} [m]。
                                           #          HUD_PLATE_POS と同じ座席の空間。None = HUD の窓の下の端から自動 (0.1.37)
PANEL_BELOW_HUD_GAP_M = 0.02               # [CONFIG] (0.1.37) 自動の位置: HUD の窓の下の端とパネルの上の端の間 [m]
PANEL_SIDE_OFFSET_M = 0.10                 # [CONFIG] (0.1.37) 自動の位置: HUD の窓の中心から左右のパネルの中心までの横の距離 [m]
PANEL_OVERLAY_WIDTH_M = 0.16               # [CONFIG] (0.1.36) パネルの幅 [m]
PANEL_TEX_PX = 512                         # [CONFIG] (0.1.36) パネルの絵の大きさ [px] (正方形)
PANEL_BG = (0, 0, 0, 110)                  # [CONFIG] (0.1.36) 背景の円の色 (R, G, B, 不透明度)。None = 背景なし (01 の Q22)
PANEL_COLOR = HUD_COLOR_GREEN              # [CONFIG] (0.1.36) 線と文字の色
PANEL_COLOR_DIM = (130, 255, 180, 110)     # [CONFIG] (0.1.36) NONE / REST の文字の色
PANEL_COLOR_ERROR = (255, 0, 255, 255)     # [CONFIG] (0.1.36) エラーの NONE (書いていない番号) の色 (赤紫、Q29-1)
PANEL_COLOR_SELECT = (0, 45, 25, 200)      # [CONFIG] (0.1.36) 選んでいる扇形の塗り。(0.1.47) 明るい緑 (130, 255, 180, 70) だと文字が読みにくいので、
                                           #   暗い緑にした (ユーザー 2026-11-26)。色を付けない暗さだけなら (0, 0, 0, 200)
PANEL_SELECT_ALPHA = round(PANEL_COLOR_SELECT[3] / 255.0, 2)   # [CONFIG] (0.1.55) 選んでいる扇形の塗りの濃さ 0 (透明)〜1。既定は上の 4 つ目の値 (200)。'panel.select_alpha'
PANEL_BG_SHAPES = ('circle', 'square', 'none')
PANEL_BG_SHAPE = 'circle'                  # [CONFIG] (0.1.47) 背景 (PANEL_BG の色) の形: 'circle' = 丸 (0.1.46 まで) / 'square' = 四角 / 'none' = 出さない。
                                           #   プロファイルの 'panel.bg_shape' が優先 (VC コンソールで選べる。ユーザー 2026-11-26)
PANEL_RINGS = False                        # [CONFIG] (0.1.47) 外と中心の丸い線を描く (0.1.46 までは描いていた)。SACC にならって消した (ユーザー 2026-11-26)
PANEL_SELECT_SHAPE = 'straight'            # [CONFIG] (0.1.54) 選んでいる扇形の外側と内側の辺: 'straight' = 直線 (ユーザー #145/018、0.1.53 は外側だけ) /
                                           #   'arc' = 円弧 (0.1.52 まで)。'panel.select_shape'
PANEL_SELECT_SHAPES = ('straight', 'arc')
PANEL_SELECT_MARK = 'both'                 # [CONFIG] (0.1.61) 選んでいる項目の印: 'sector' = 扇形の塗りだけ (0.1.60 まで) / 'arrow' = 中心から項目へ向く矢印だけ /
                                           #   'both' = 両方。矢印の絵は media/hotas_sacc/selectdiaglam_arrow.png (ユーザーの素材 2026-12-01)。'panel.select_mark'
PANEL_SELECT_MARKS = ('sector', 'arrow', 'both')
PANEL_ARROW_SCALE = 1.0                    # [CONFIG] (0.1.61) 矢印の長さの倍率 (1.0 = 中心から文字の手前まで。素材は左右対称なので大きさだけ)。'panel.arrow_scale'
PANEL_INNER_RING = True                    # [CONFIG] (0.1.61) 中心の円 (内側の円の線) を描く。ユーザーの作例 (2026-12-04、SACC の形)。'panel.inner_ring'
                                           #   (PANEL_RINGS = True のときは外の円といっしょに 0.1.46 までの形で描く)
PANEL_PING_FILE = 'selectdiaglam_ping.png' # [CONFIG] (0.1.61) 実行中の項目の印 (台形、ping)。中心の円のすぐ外に、項目の向きに置く (細い方が中心)
PANEL_PING_SIZE = 0.075                    # [CONFIG] (0.1.61) ping の幅 (パネルの絵の幅に対する割合)
PANEL_PING_INSET = 0.5                     # [CONFIG] (0.1.61) ping の長さのうち、中心の円の線より内側に入れる割合。0 = 線のすぐ外から、
                                           #   0.5 = 線をまたいで半分ずつ (SACC の見た目。ユーザー 2026-12-04「外に寄りすぎ」)
PANEL_PING_COLOR = (130, 255, 80, 255)     # [CONFIG] (0.1.61) クルーズ (標準) が入っているときの ping の色 (素材の明るい緑)
PANEL_PING_COLOR_CENTER = (80, 200, 255, 255)   # [CONFIG] (0.1.61) クルーズ (センター、CRUISE C) のときの ping の色 (色分け。ユーザー案 2026-12-04)
PANEL_STICK_DOT = True                     # [CONFIG] (0.1.61) パネルの中心にスティックの位置の点 (◎) を出す。'panel.stick_dot'
                                           #   描画スレッドが、パネルの絵 (作り直さない) と点を出力のテクスチャに重ねて描く (HudPlateOverlay._panel_compose。
                                           #   ユーザー 2026-12-04「HUD のような描画形式」。別のオーバーレイだと矢印がちらついた)
PANEL_STICK_DOT_SIZE = 0.09                # [CONFIG] (0.1.61) 点の直径 (パネルの高さに対する割合)
PANEL_STICK_DOT_RANGE = 1.0                # [CONFIG] (0.1.61) スティックを倒しきったときの点の位置 (1.0 = 中心の円のふち)
PANEL_STICK_DOT_COLOR = (130, 255, 180, 255)   # [CONFIG] (0.1.61) 点の色 (外の輪は同じ色、中は塗る = ◎)
PANEL_ASPECT = 1.15                        # [CONFIG] (0.1.61) パネルの横長の割合 (横 / 縦、1.0〜2.0)。項目の間隔と背景だけを横に広げ、文字・中心の円・
                                           #   矢印は伸ばさない。SACC のパネルは横長 (ユーザー 2026-12-04)。'panel.aspect'。パネルの高さは panel.width_m、
                                           #   幅は panel.width_m x この値
PANEL_ARROW_FILE = 'selectdiaglam_arrow.png'   # [CONFIG] (0.1.61) 矢印の絵。下の端の真ん中 = 中心、上 = 矢の先 として回す
PANEL_DIVIDER_TRIM = 0.10                  # [CONFIG] (0.1.47) 境目の斜線の両端を、線の長さのこの割合ずつ削る (0 = 中心の円から外の円まで)
POV_MODE_NEEDS_EXTRA_TOUCH = True          # [CONFIG] (0.1.40) 十字キーモードに入るのは「左スティックのタッチ + POV_MODE_EXTRA_TOUCH_IDS (Y) のタッチ」のときだけ。False = 0.1.39 までと同じ (スティックのタッチかアプリメニューだけで入る)
POV_MODE_EXTRA_TOUCH_IDS = [1]             # [CONFIG] (0.1.40) 一緒に触れているボタンの番号 (openvr の EVRButtonId)。0.1.41: 1 = k_EButton_ApplicationMenu = 左 Y ボタン (実機で確かめた。7 = X)
PANEL_HIDE_RIGHT_IN_POV = False            # [CONFIG] (0.1.36) 十字キーモードの間、右パネルを隠す (0.1.40: 既定は隠さない。にいちごさんの決定)
PANEL_GLYPH_SIDE = 'left'                  # [CONFIG] (0.1.46) 項目のボタン番号から自動で出すパッドの印を、ラベルの 'left' (左) / 'right' (右) に出す。
                                           #   'off' = 自動では出さない (ラベルに書いた {A} と、項目の "glyph" に書いた印だけ)。プロファイルの 'panel.glyph_side' が優先
PANEL_GLYPH_MAP = {                        # [CONFIG] (0.1.46) vJoy のボタン番号 → パッドの印の名前 (HUD_BUTTON_GLYPHS)。プロファイルの 'panel.glyph_map' が優先 (全部を置き換える)
    '1': 'A', '2': 'B', '3': 'X', '4': 'Y', '5': 'LB', '6': 'RB',   #   既定は DirectInput の Xbox のパッドの並び
    '7': 'VIEW', '8': 'MENU', '9': 'LS', '10': 'RS',                #   (作業資料室/パッド_DirectInputのボタン番号_XboxOne.jpg)
}
PANEL_GLYPH_GAP = 0.25                     # [CONFIG] (0.1.46) 印とラベルの間 (文字の大きさに対する割合)


def read_panel_glyph_settings(settings):
    """(0.1.46) プロファイルの settings から (印を出す側, {番号の文字: 印の名前}) を読む。おかしい値は警告して既定。
    十字キーの印 (DPAD*) は今は出さない (ユーザーの決定 2026-11-23)。"""
    settings = settings or {}
    side = settings.get('panel.glyph_side', PANEL_GLYPH_SIDE)
    if side not in ('left', 'right', 'off'):
        print("[Panel] Warning: 'panel.glyph_side' は left / right / off のどれか (今の値 {!r})。{!r} を使います".format(side, PANEL_GLYPH_SIDE))
        side = PANEL_GLYPH_SIDE
    raw = settings.get('panel.glyph_map', PANEL_GLYPH_MAP)
    if not isinstance(raw, dict):
        print("[Panel] Warning: 'panel.glyph_map' は {\"番号\": \"印の名前\"} の形で書いてください。既定を使います")
        raw = PANEL_GLYPH_MAP
    gmap = {}
    for k, v in raw.items():
        name = str(v).strip().upper()
        if name not in HUD_BUTTON_GLYPHS or name.startswith('DPAD'):
            print("[Panel] Warning: 'panel.glyph_map' の {} の印 {!r} は使えません。捨てます".format(k, v))
            continue
        try:
            gmap[str(int(k))] = name
        except (TypeError, ValueError):
            print("[Panel] Warning: 'panel.glyph_map' の番号 {!r} は数ではありません。捨てます".format(k))
    return side, gmap


def panel_label_glyph(ps, row):
    """(0.1.46) 項目のラベルに足すパッドの印の名前 (無ければ None)。
    項目の "glyph": false = 出さない / "LB" などの名前 = それを出す / 書いていない = ボタン番号から自動 (panel.glyph_map)。
    ラベルにもう {A} などの印が書いてあれば、自動では足さない。"""
    g = row.get('glyph')
    if g is False:
        return None
    if isinstance(g, str) and g.strip():
        name = g.strip().upper()
        return name if (name in HUD_BUTTON_GLYPHS and not name.startswith('DPAD')) else None
    side = getattr(ps, 'glyph_side', 'off')
    if side == 'off' or row.get('command') != 'vjoy_button':
        return None
    label = str(row.get('label', ''))
    if any(hud_glyph_token_name(p) for p in re.split(HUD_GLYPH_TOKEN_RE, label) if p):
        return None
    try:
        num = str(int((row.get('args') or {}).get('button')))
    except (TypeError, ValueError):
        return None
    return (getattr(ps, 'glyph_map', None) or {}).get(num)


def _panel_run_box(font, text):
    """(0.1.46) 文字の (送り幅, 上, 下) [px]。描く原点からの値 (印のフォントと文字のフォントで高さをそろえるため)。"""
    try:
        b = font.getbbox(text)
        return b[2], b[1], b[3]
    except AttributeError:
        w, h = font.getsize(text)
        return w, 0, h


def _panel_text_size(font, text):
    """(0.1.36) 文字の幅と高さ [px]。新しい Pillow (getbbox) と古い Pillow (getsize) の両方で動く。"""
    try:
        b = font.getbbox(text)
        return b[2] - b[0], b[3] - b[1]
    except AttributeError:
        return font.getsize(text)


def _panel_ring(c, r, a0, a1, steps):
    """(0.1.36) 中心 c、半径 r の円弧の点 (角度は真上 0°、時計回り [度])。"""
    pts = []
    for k in range(steps + 1):
        a = math.radians(a0 + (a1 - a0) * k / float(steps))
        pts.append((c + r * math.sin(a), c - r * math.cos(a)))
    return pts


def _panel_label_runs(fonts, text, fs):
    """(0.1.46) ラベルを (文字, フォント, 送り幅) の並びにし、全体の幅・上・下 [px] も返す。{btn:A} / {A} はパッドのフォント。"""
    out = []
    w, top, bot = 0.0, None, None
    for t, f in fonts._runs({'text': text, 'size': fs, 'font': HUD_TEXT_FONT}):
        adv, t0, t1 = _panel_run_box(f, t)
        out.append((t, f, adv))
        w += adv
        top = t0 if top is None else min(top, t0)
        bot = t1 if bot is None else max(bot, t1)
    return out, w, (top or 0), (bot or 0)


def panel_bg_shape(settings):
    """(0.1.47) プロファイルの settings から背景の形を読む (おかしい値は既定)。"""
    v = (settings or {}).get('panel.bg_shape', PANEL_BG_SHAPE)
    return v if v in PANEL_BG_SHAPES else PANEL_BG_SHAPE


_PANEL_ARROW_IMG = {}


def _panel_arrow_image(name=None):
    """(0.1.61) パネルの素材 (既定は矢印) を読む (透明な余白を切り詰める)。無ければ None (警告は 1 回だけ)。"""
    name = name or PANEL_ARROW_FILE
    if name in _PANEL_ARROW_IMG:
        return _PANEL_ARROW_IMG[name]
    img = None
    here = os.path.abspath(os.path.dirname(__file__))
    for d in (os.path.join(here, 'media', 'hotas_sacc'), os.path.join(here, 'media')):
        p = os.path.join(d, name)
        if os.path.exists(p):
            try:
                img = Image.open(p).convert('RGBA')
                bb = img.getbbox()
                if bb:
                    img = img.crop(bb)
            except Exception as e:
                print("[Panel] Warning: 矢印の絵 {} を読めません: {}".format(p, e))
                img = None
            break
    if img is None:
        print("[Panel] Warning: パネルの絵 {} が無いので、描きません".format(name))
    _PANEL_ARROW_IMG[name] = img
    return img


def _panel_draw_ping(img, c, r_from, width, angle_deg, color):
    """(0.1.61) ping (台形) を、細い方の端が中心から r_from の所、広い方が外を向くように、angle_deg (真上 0、時計回り) の向きで重ねる。
    素材の不透明度だけを使い、color で塗る。"""
    src = _panel_arrow_image(PANEL_PING_FILE)
    if src is None or width < 3:
        return
    k = float(width) / max(1, src.size[0])
    a = src.resize((max(1, int(round(src.size[0] * k))), max(1, int(round(src.size[1] * k)))), Image.LANCZOS)
    solid = Image.new('RGBA', a.size, tuple(color[:3]) + (255,))
    alpha = a.split()[3].point(lambda v: int(v * (color[3] if len(color) > 3 else 255) / 255.0))
    solid.putalpha(alpha)
    S = img.size[0]
    canvas = Image.new('RGBA', (S, S), (0, 0, 0, 0))
    r_from = max(0.0, float(r_from) - a.size[1] * max(0.0, min(1.0, float(PANEL_PING_INSET))))   # 円の線をまたぐ
    y0 = int(round(c - r_from - a.size[1]))                     # 下の端 (細い方) が中心から r_from の所
    if y0 < 0:
        return
    canvas.alpha_composite(solid, (max(0, int(round(c - a.size[0] / 2.0))), y0))
    img.alpha_composite(canvas.rotate(-float(angle_deg), resample=Image.BICUBIC))


def _panel_draw_arrow(img, c, length, angle_deg):
    """(0.1.61) 矢印を、下の端の真ん中が (c, c)、先が angle_deg (真上 0、時計回り) の向きになるように重ねる。"""
    src = _panel_arrow_image()
    if src is None or length < 4:
        return
    k = float(length) / max(1, src.size[1])
    a = src.resize((max(1, int(round(src.size[0] * k))), max(1, int(round(src.size[1] * k)))), Image.LANCZOS)
    S = img.size[0]
    L = min(a.size[1], int(c))                                  # 絵の外へははみ出さない (alpha_composite の位置は 0 以上)
    if L < a.size[1]:
        a = a.crop((0, a.size[1] - L, a.size[0], a.size[1]))
    canvas = Image.new('RGBA', (S, S), (0, 0, 0, 0))
    canvas.alpha_composite(a, (max(0, int(round(c - a.size[0] / 2.0))), max(0, int(round(c - L)))))   # 下の端の真ん中 = 絵の中心
    img.alpha_composite(canvas.rotate(-float(angle_deg), resample=Image.BICUBIC))   # 絵の中心のまわりに回す (時計回り)


def draw_panel_image(ps, fonts, size=None, bg_shape=None, bg_alpha=None, select_shape=None, select_alpha=None, text_scale=None,
                     select_mark=None, arrow_scale=None, inner_ring=None, pings=None, aspect=None):
    """(0.1.36) PanelState の今の階層を、ラジアルのパネルの絵 (PIL の RGBA) にする。
    (0.1.47) bg_shape = 'circle' / 'square' / 'none' (None = PANEL_BG_SHAPE)。
    (0.1.52) bg_alpha = 背景の濃さ 0〜1 (None = PANEL_BG の 4 つ目の値)。
    (0.1.54) select_shape = 選んでいる扇形の辺 'straight' / 'arc' (None = PANEL_SELECT_SHAPE)。
    (0.1.55) select_alpha = 選んでいる扇形の濃さ 0〜1 (None = PANEL_COLOR_SELECT の 4 つ目の値)。
    (0.1.61) text_scale = 文字の大きさの倍率 (None = PANEL_TEXT_SCALE)。select_mark = 'sector' / 'arrow' / 'both'
    (None = PANEL_SELECT_MARK)。arrow_scale = 矢印の長さの倍率 (None = PANEL_ARROW_SCALE)。
    inner_ring = 中心の円の線 (None = PANEL_INNER_RING)。pings = {スロット: 色} 実行中の項目に ping (台形) を出す。
    aspect = 横長の割合 (None = PANEL_ASPECT)。項目の間隔と背景だけを横に広げ、文字・中心の円・矢印・ping は伸ばさない。
    横 S x aspect の絵に描いてから S x S に縮めて返す (テクスチャは正方形のまま)。オーバーレイ側でテクセルの縦横比 aspect を
    掛けて、元の横長に戻す (HudPlateOverlay.panel_request の texel_aspect)。"""
    S = int(size or PANEL_TEX_PX)
    ts = max(0.5, min(2.0, float(PANEL_TEXT_SCALE if text_scale is None else text_scale)))
    A = max(1.0, min(2.0, float(PANEL_ASPECT if aspect is None else aspect)))     # 0.1.61
    W = int(round(S * A))
    img = Image.new('RGBA', (W, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    c = S / 2.0               # 縦の中心 (と、横に広げる前の横の中心)
    cx = W / 2.0              # 0.1.61: 横の中心

    def XA(pts):              # 0.1.61: 正方形のときの点を、横に広げた絵の点にする
        return [(cx + (px - c) * A, py) for px, py in pts]

    def ang_a(deg):           # 0.1.61: 横に広げた絵での、項目への向き [度]
        r = math.radians(deg)
        return math.degrees(math.atan2(math.sin(r) * A, math.cos(r)))

    def paste_sq(sq):         # 0.1.61: 正方形 (S x S) の層を真ん中に重ねる
        img.alpha_composite(sq, (int(round(cx - c)), 0))
    R = S * 0.44              # 外の円
    r_in = S * 0.11           # 中心の円
    r_lab = S * 0.29          # 文字の中心
    lw = max(2, S // 170)
    n = ps.slot_count()
    w = 360.0 / n
    shape = bg_shape or PANEL_BG_SHAPE
    bg = PANEL_BG
    if bg is not None and bg_alpha is not None:
        bg = tuple(bg[:3]) + (int(round(255 * max(0.0, min(1.0, float(bg_alpha))))),)   # 0.1.52
    if bg is not None and shape == 'square':
        d.rectangle([cx - R * A, c - R, cx + R * A, c + R], fill=bg)
    elif bg is not None and shape != 'none':
        d.ellipse([cx - R * A, c - R, cx + R * A, c + R], fill=bg)
    mark = select_mark if select_mark in PANEL_SELECT_MARKS else PANEL_SELECT_MARK
    if ps.selected is not None and int(ps.selected) <= n and mark != 'arrow':
        i = int(ps.selected) - 1
        a0, a1 = i * w - w / 2.0, i * w + w / 2.0
        straight = (select_shape or PANEL_SELECT_SHAPE) == 'straight'  # 0.1.54: 外側も内側も、両端の 2 点だけ (直線)
        sel_fill = PANEL_COLOR_SELECT
        if select_alpha is not None:                                    # 0.1.55
            sel_fill = tuple(PANEL_COLOR_SELECT[:3]) + (int(round(255 * max(0.0, min(1.0, float(select_alpha))))),)
        sel = Image.new('RGBA', (W, S), (0, 0, 0, 0))                  # 0.1.61: 別の層に描いて重ねる (下の背景に足す)
        ImageDraw.Draw(sel).polygon(XA(_panel_ring(c, R, a0, a1, 1 if straight else 24) + _panel_ring(c, r_in, a1, a0, 1 if straight else 12)),
                                    fill=sel_fill)
        img.alpha_composite(sel)
    if ps.selected is not None and int(ps.selected) <= n and n > 1 and mark in ('arrow', 'both'):
        k = max(0.2, min(2.0, float(PANEL_ARROW_SCALE if arrow_scale is None else arrow_scale)))
        try:
            sq = Image.new('RGBA', (S, S), (0, 0, 0, 0))
            _panel_draw_arrow(sq, c, (r_lab - S * 0.06) * k, ang_a((int(ps.selected) - 1) * w))   # 0.1.61: 中心から項目の文字の手前まで
            paste_sq(sq)
        except Exception as e:
            print("[Panel] Warning: 矢印を描けません: {}".format(e))
    for slot, col in sorted((pings or {}).items()):                      # 0.1.61: 実行中の項目 (クルーズなど)
        if str(slot).isdigit() and 1 <= int(slot) <= n and n > 1:
            try:
                sq = Image.new('RGBA', (S, S), (0, 0, 0, 0))
                _panel_draw_ping(sq, c, r_in, S * float(PANEL_PING_SIZE), ang_a((int(slot) - 1) * w), col)
                paste_sq(sq)
            except Exception as e:
                print("[Panel] Warning: ping を描けません: {}".format(e))
    fg = Image.new('RGBA', (W, S), (0, 0, 0, 0))     # 0.1.61: 線と文字の層。最後に重ねる
    d = ImageDraw.Draw(fg)
    if PANEL_RINGS:
        d.line(XA(_panel_ring(c, R, 0, 360, 96)), fill=PANEL_COLOR, width=lw)
        d.ellipse([cx - r_in, c - r_in, cx + r_in, c + r_in], outline=PANEL_COLOR, width=lw)
    elif PANEL_INNER_RING if inner_ring is None else inner_ring:
        d.ellipse([cx - r_in, c - r_in, cx + r_in, c + r_in], outline=PANEL_COLOR, width=lw)   # 0.1.61: 中心の円だけ (横に伸ばさない)
    if n > 1:
        trim = (R - r_in) * max(0.0, min(0.45, float(PANEL_DIVIDER_TRIM)))     # 0.1.47: 両端を削る
        r0, r1 = r_in + trim, R - trim
        for i in range(n):
            a = math.radians(i * w - w / 2.0)
            d.line([(cx + r0 * math.sin(a) * A * _panel_dvd_in(a, A, r_in, r0), c - r0 * math.cos(a) * _panel_dvd_in(a, A, r_in, r0)),
                    (cx + r1 * math.sin(a) * A, c - r1 * math.cos(a))],
                   fill=PANEL_COLOR, width=lw)
    # 文字 (扇形の幅に収まるまで小さくする)
    max_w = S * 0.30 if n <= 2 else min(S * 0.30, 2.0 * r_lab * math.sin(math.radians(w / 2.0)) * 0.92)
    for i in range(n):
        slot = str(i + 1)
        kind = ps.slot_kind(slot)
        row = ps.table().get(slot) or {}
        color = PANEL_COLOR
        if kind == 'back':
            text = 'BACK'
        elif kind == 'error_none':
            text, color = 'NONE', PANEL_COLOR_ERROR
        elif kind in ('none', 'rest'):
            text, color = str(row.get('label', kind.upper())), PANEL_COLOR_DIM
        else:
            text = str(row.get('label', slot))
        text = text.upper().replace('\\N', '\n')     # 0.1.61: 改行。JSON の "\n" (本当の改行) か、文字の \n (バックスラッシュと n) で行を分ける
        lines = [t.strip() for t in text.split('\n')][:3] or ['']   #   3 行まで
        glyph = panel_label_glyph(ps, row) if kind not in ('back', 'error_none') else None   # 0.1.46: パッドの印
        if glyph:
            tok = '{btn:' + glyph + '}'
            if getattr(ps, 'glyph_side', 'left') == 'right':
                lines[-1] = lines[-1] + ' ' + tok
            else:
                lines[0] = tok + ' ' + lines[0]
        fs = int(S * 0.066 * ts)                        # 0.1.61: 倍率
        nl = len(lines)
        while True:
            meas = [_panel_label_runs(fonts, t, fs) for t in lines]   # 各行 (runs, 幅, 上, 下)
            tri = fs * 0.55 if kind == 'folder' else 0.0     # フォルダの印 (▸ を描く。HUD のフォントに '>' が無いので図形で。最後の行の右)
            widest = max(m[1] + (tri * 1.4 if j == nl - 1 else 0.0) for j, m in enumerate(meas))
            pitch = fs * 1.15
            if (widest <= max_w and pitch * nl <= S * 0.20) or fs <= 10:
                break
            fs -= 2
        if n == 1:
            x, y = cx, c - (r_in + R) / 2.0
        else:
            a = math.radians(i * w)
            k = 1.08 if n > 4 else 0.92                  # 項目が少ないと扇形が広いので、文字を少し内側へ
            x, y = cx + r_lab * math.sin(a) * k * A, c - r_lab * math.cos(a) * k   # 0.1.61: 横は A 倍に広げる
        for j, (runs, tw, top, bot) in enumerate(meas):
            ly = y + (j - (nl - 1) / 2.0) * pitch        # 行の中心 (全体の真ん中が y)
            tri_j = tri if j == nl - 1 else 0.0
            x0 = x - (tw + tri_j * 1.4) / 2.0
            rx = x0
            for t, f, adv in runs:                       # 0.1.46: 文字と印を順に描く (上下は行の真ん中にそろえる)
                d.text((rx, ly - (top + bot) / 2.0), t, font=f, fill=color)
                rx += adv
            if tri_j:
                tx = x0 + tw + tri_j * 0.4
                d.polygon([(tx, ly - tri_j / 2.0), (tx + tri_j, ly), (tx, ly + tri_j / 2.0)], fill=color)
    # 上に今の階層 (区切りは '/'。HUD のフォントに '>' が無い)
    crumb = ' / '.join(ps.stack).upper()
    font = fonts.get(HUD_TEXT_FONT, int(S * 0.045 * ts))
    tw, th = _panel_text_size(font, crumb)
    d.text((cx - tw / 2.0, S * 0.005), crumb, font=font, fill=PANEL_COLOR)
    img.alpha_composite(fg)
    if W != S:
        img = img.resize((S, S), Image.LANCZOS)     # 0.1.61: テクスチャは正方形。オーバーレイのテクセルの縦横比で横長に戻す
    return img


def _panel_dvd_in(a, A, r_in, r0):
    """(0.1.61) 境目の線の内側の端を、横に広げても中心の円 (伸ばさない) の外に保つための倍率 (横に広げない向きでは 1)。"""
    sx, sy = math.sin(a) * A, math.cos(a)
    m = math.hypot(sx, sy)
    if m <= 1e-6:
        return 1.0
    return max(1.0, (r_in * 1.15) / (r0 * m)) if r0 * m < r_in * 1.15 else 1.0


class Joystick(RightTrackpadAxisDisablerMixin, LeftTrackpadAxisDisablerMixin, VirtualPad):
    def __init__(self):
        print("=== {} ===".format(app_version_text()))
        self.amplification = 1
        super().__init__()
        self.x = 0
        self.y = 0
        self._vbtn_state = {}          # vJoy ボタン番号 -> 押されているか (通知インジゲータ用)
        self.bus = None                # InputBus (INPUT_BUS_ENABLED = False か、作れなかったときは None)
        self.inputs = None             # InputLayer (0.1.21。INPUT_BINDINGS_ENABLED = False か、バスが無いときは None)
        self.cruise_center = False     # センタークルーズ中か (0.1.42 から DriveAssist.cruise_center を毎フレーム写す。HUD は 'C' と表示)
        self._hook_vjoy_buttons()
        self._make_input_layer()

        # Throttle に感度 (sensitivity) を設定可能 (例: 1.0 = 標準感度)
        # メインスロットル(throttle_z)のみリミッターを有効化 (enable_limiter=True)
        self.throttle_z = Throttle(size=0.3, inverted=True, sensitivity=1.0, enable_limiter=True)
        self.throttle_y = Throttle(size=0.2, sensitivity=1.0, enable_limiter=False)
        self.throttle_x = Throttle(size=90, sensitivity=1.0, enable_limiter=False)

        self.vclink = None
        try:
            self.vclink = VcLink(self)     # 0.1.44: VC コンソールとのつなぎ (状態・命令・コンソールの窓)
        except Exception as e:
            print("[GUI] Warning: VC コンソールとつなげません: {}".format(e))
        if VC_GUI_AUTOSTART and not vc_gui_alive():
            vc_gui_start()             # 0.1.42: PC の画面の窓 (ログ・設定・パネルの編集)。0.1.44: もう開いていれば、それを使う
        self.cfgmode = ConfigMode(self)  # 0.1.43: コンフィグモード
        self._config_request = False   # 0.1.43: パネルの項目 'config' で入る
        self._user_applied = False     # 0.1.43: users/vc_user.json を HUD に効かせたか
        self.assist = None             # 0.1.42: ブレーキとクルーズ (DriveAssist)。プロファイルを読むたびに作り直す
        self._hud_holds = {}           # 0.1.42: HUD の印を消すまでの時刻 (_hud_hold)
        self._make_drive_assist()

        self.grabbable_x = Throttle(size=1, starting=0.5)
        self.grabbable_y = Throttle(size=1, starting=0.5)
        self.grabbable_z = Throttle(size=1, starting=0.5)

        self._joystick_grabbed = False
        self.grab_base_q = None

        self.max_angle_range = 60
        # 軸ごとの最大角度[度]。小さいほど敏感。ラダー(yaw)が敏感なら max_angle_yaw を大きくする
        # (0.1.50) 既定は STICK_MAX_ANGLE_*。プロファイルの 'stick.max_angle_x/y/z' があればそちら (_stick_outputs で読む)
        self.max_angle_pitch = STICK_MAX_ANGLE_Y
        self.max_angle_roll = STICK_MAX_ANGLE_X
        self.max_angle_yaw = STICK_MAX_ANGLE_Z
        self.grab_heading = 0.0
        self._log_fp = None

        self.povytouchtoggle = False
        self.joysticknotouchpov = False
        self.left_app_menu_pressed = False

        self.left_touchpad_touched = False
        self.right_touchpad_touched = False
        self.left_touched_buttons = set()
        self.right_touched_buttons = set()

        self.left_touch_mask = 0
        self.right_touch_mask = 0

        self.pov_touch_ids = [32]

        self.dpad = VirtualDPad()
        self.pov_buttons = [19, 20, 21, 22]
        self.dpad_debug_hud = bool(DPAD_DEBUG_HUD)   # Q29-3 調査用
        self.hud_debug_rows = bool(HUD_DEBUG_ROWS)   # 0.1.46: デバッグ用の段を出すか
        self._dpad_dbg_out = '-'                     # 最後に vJoy に出したもの (POV の角度 / ボタン番号)
        self._dpad_dbg_vals = {}
        self._dpad_dbg_time = 0.0

        self.enable_oneshot_mode = False

        self._hud_axes = (0.5, 0.5, 0.5)
        self.is_cece27_active = False
        self.is_pov_mode = False          # 十字キーモード中か (HUDの十字アイコン表示用)
        self.throttle_pivot_offset = THROTTLE_PIVOT_OFFSET
        self._pivot_source = 'constant'
        self._pivot_cal = None
        self._cal_phase = None        # None / 'wait' / 'record'
        self._cal_t = 0.0
        self._component_tried = False
        self._load_pivot_file()
        print("[Throttle] Cキー(コンソール)で手首ピボット計測 (3秒後に開始/振動1回→5秒回す→振動2回で完了)")
        self.hud_swap_yaw_roll = HUD_SWAP_YAW_ROLL

        # --- HUD 初期化 --- (位置・大きさは [CONFIG] HUD_PLATE_POS ほか。失敗しても操作は続けられる)
        try:                                       # 0.1.61: 起動するプロファイルの起動時の設定 (STARTUP_SETTINGS) を先に入れる
            prof0 = load_input_profile(startup_profile_file())
            apply_startup_settings((prof0 or {}).get('settings') or {})
        except Exception as e:
            print("[Settings] Warning: 起動時の設定を読めません: {}: {}".format(type(e).__name__, e))
        self.hud = HudPlateOverlay(debug=False)
        if not self.hud.initialized:
            self.hud = None

    def _hook_vjoy_buttons(self):
        """vJoy へ出すボタンの状態を見張り、HUD の通知 ('vbtn:番号') に使えるようにする。

        0.1.19: INPUT_BUS_ENABLED なら self.device を InputBus で包み、その OR 済みのボタンの状態 (bus.buttons) を
        そのまま通知に使う。VirtualPad (_virtualpad.py) の書き込みも self.device 経由なので、全部バスを通る。
        False か、作れなかったときは、0.1.18 までと同じく set_button に見張りを付ける。"""
        if INPUT_BUS_ENABLED:
            try:
                self.bus = InputBus(self.device)
                self.device = self.bus
                self._vbtn_state = self.bus.buttons
                print("[Bus] vJoy への出力を InputBus 経由にしました (INPUT_BUS_ENABLED)")
                return
            except Exception as e:
                self.bus = None
                print("[Bus] Warning: InputBus を作れません。直接書き込みで続けます: {}".format(e))
        try:
            dev = self.device
            orig = dev.set_button
            state = self._vbtn_state

            def hooked(b_id, value, *a, **k):
                state[b_id] = bool(value)
                return orig(b_id, value, *a, **k)
            dev.set_button = hooked
        except Exception as e:
            print("[HUD Warning] vJoyボタンの監視を付けられません: {}".format(e))

    def _make_input_layer(self):
        """0.1.21: InputLayer を作る (INPUT_BINDINGS_ENABLED かつバスがあるとき)。作れなければ 0.1.20 の道で続ける。"""
        if not INPUT_BINDINGS_ENABLED or self.bus is None:
            return
        try:
            self.inputs = InputLayer(self, self.bus, profile=load_input_profile(startup_profile_file()))   # 0.1.47: 前回のものを引き継ぐ
            # 割り当ての既定値が _virtualpad.py の BUTTONS と食い違っていないか (どちらかを直したとき用)
            try:
                from steam_vr_wheel._virtualpad import BUTTONS as _vp_buttons
                for hand in ('left', 'right'):
                    for button, b_id in _vp_buttons[hand].items():
                        want = 'vjoy_zone_button' if b_id in (-1, -2) else 'vjoy_button'
                        in_name = self.inputs.button_name(hand, button)
                        if button == openvr.k_EButton_SteamVR_Trigger and self.inputs.trigger_button_from == 'analog':
                            in_name = hand + '.trigger_full'      # 0.1.24: トリガーのボタンはアナログの引き切りから
                        got = self.inputs._bind.get(in_name, [])
                        ok = any(c == want and (want != 'vjoy_button' or a.get('button') == b_id) for c, a in got)
                        if not ok:
                            print("[Input] Warning: 割り当ての既定値が _virtualpad.BUTTONS と違います: {} -> {}".format(
                                in_name, b_id))
            except Exception as e:
                print("[Input] Warning: BUTTONS との照合をできません: {}".format(e))
            if self.trackpad_left_enabled or self.trackpad_right_enabled:
                print("[Input] Warning: スティックの軸の出力 (trackpad_*_enabled) は InputLayer にまだ無いので出ません")
            self._print_input_layer()
        except Exception as e:
            self.inputs = None
            print("[Input] Warning: InputLayer を作れません。0.1.20 の道で続けます: {}".format(e))

    def _print_input_layer(self):
        inp = self.inputs
        print("[Input] 生の入力を InputLayer 経由にしました (INPUT_BINDINGS_ENABLED)。プロファイル: {}。トリガーのボタン: {}".format(
            inp.profile_name,
            'アナログの引き切り ({:.2f} で押す / {:.2f} で離す)'.format(inp.thresholds[1], inp.thresholds[2])
            if inp.trigger_button_from != 'steamvr' else 'SteamVR の「押した」'))

    def input_profile_next(self):
        """(0.1.25) コマンド 'input_profile_next': profiles/ の中の次のプロファイルに切り替える。
        押しているボタンを全部離してから、新しい InputLayer を作る (トリガーのロックなどの状態は始めから)。"""
        if self.inputs is None:
            print("[Input] InputLayer を使っていないので切り替えられません (INPUT_BINDINGS_ENABLED = False)")
            return
        names = list_input_profiles()
        if not names:
            print("[Input] {} にプロファイルがありません".format(INPUT_PROFILE_DIR))
            return
        cur = os.path.basename(self.inputs.profile_path) if self.inputs.profile_path else None
        nxt = names[(names.index(cur) + 1) % len(names)] if cur in names else names[0]
        self.input_profile_load(nxt)

    def input_profile_load(self, name, keep_prev=False):
        """(0.1.43) プロファイル name (profiles/ の中のファイル名) を読んで切り替える (N キーとコンフィグメニューが使う)。
        前のプロファイルを「直前の 1 件」として覚える (PREV。keep_prev = True なら覚え直さない = 同じものの読み直し)。"""
        if self.inputs is None:
            return False
        prof = load_input_profile(name)
        if prof is None:
            print("[Input] {} を読めなかったので、今のプロファイルのままにします".format(name))
            return False
        old = self.inputs
        cur = os.path.basename(old.profile_path) if old.profile_path else None
        old.release_panel_buttons()
        old.release_all()
        self.inputs = InputLayer(self, self.bus, profile=prof)
        self.inputs.trigger_test = old.trigger_test
        if not keep_prev and cur and cur != name:
            self.cfgmode.prev_profile = cur
        print("[Input] プロファイルを切り替えました: {} ({})".format(prof['name'], name))
        if not keep_prev:
            save_user_setting('profile.last', os.path.basename(name), None)   # 0.1.47: 次の起動でこれを読む
        self._print_input_layer()
        self._make_drive_assist()          # 0.1.42: ブレーキとクルーズも新しい settings で作り直す (クルーズは切れる)
        self._apply_profile_hud_mode('プロファイルの切り替え')   # 0.1.55
        self._apply_profile_hud_position('プロファイルの切り替え')   # 0.1.56
        return True

    def _apply_profile_hud_position(self, why):
        """(0.1.56) HUD の位置をプロファイルごとに。プロファイルの 'hud.position' (users/ の保存を含む) → users/vc_user.json の
        'hud.position' (0.1.55 までの全体の保存) → [CONFIG] の値の順に使う。以後の保存は今のプロファイルへ。"""
        hud = self.hud
        if hud is None or not getattr(hud, 'initialized', False) or not hasattr(hud, 'apply_position'):
            return
        inp = self.inputs
        hud.position_profile = inp.profile_path if inp is not None else None
        prof_name = os.path.basename(hud.position_profile) if hud.position_profile else None
        st = load_user_settings(hud.position_profile).get('hud.position') if hud.position_profile else None
        if not isinstance(st, dict) and inp is not None:
            st = inp.settings.get('hud.position')            # プロファイルの JSON に直接書いた位置
        if isinstance(st, dict):
            hud.apply_position(st, 'プロファイル {}'.format(prof_name))
            return
        g = load_user_settings(None).get('hud.position')
        if isinstance(g, dict):
            hud.apply_position(g, '全体の users/vc_user.json')
            return
        hud.default_position()
        print("[HUD] HUD の位置は [CONFIG] の値です ({}、{} に保存なし)".format(why, prof_name or '-'))
        if hasattr(hud, 'log_base_eye'):
            hud.log_base_eye(why)

    def _apply_profile_hud_mode(self, why):
        """(0.1.55) HUD MODE をプロファイルごとに。プロファイルの 'hud.mode' (users/ の上書きを含む) → users/vc_user.json の
        'hud.mode' → HUD_DEPTH_MODE の順に使う。今と同じなら何もしない。HUD がまだ無ければ何もしない (起動時に呼び直す)。"""
        hud = self.hud
        if hud is None or not getattr(hud, 'initialized', False):
            return
        modes = getattr(hud, 'MODES', ())
        s = self.inputs.settings if self.inputs is not None else {}
        mode, src = s.get('hud.mode'), 'プロファイル'
        if mode not in modes:
            mode, src = load_user_settings(None).get('hud.mode'), 'users/vc_user.json'
        if mode not in modes:
            mode, src = HUD_DEPTH_MODE, '既定'
        if getattr(hud, 'mode', None) != mode:
            print("[Config] HUD MODE {} ({}、{})".format(str(mode).upper(), src, why))
            hud.set_mode(mode)

    def gui_setting(self, c):
        """(0.1.55) VC コンソールで変えた設定 1 つを、その場で使う (保存はしない。VC コンソールの保存ボタンでプロファイルに入る)。
        c = {"file", "key", "value", "remove"}。今のプロファイルと違うファイルの命令は捨てる。
        remove = True (VC コンソールで「プロファイルに書く」を外した) なら、users/ の値か [CONFIG] の値に戻す。"""
        inp = self.inputs
        cur = os.path.basename(inp.profile_path) if (inp is not None and inp.profile_path) else None
        f = os.path.basename(str(c.get('file') or ''))
        key = str(c.get('key') or '')
        if not cur or f.lower() != cur.lower():
            print("[GUI] VC コンソールの設定 {} は、今のプロファイル ({}) のものではないので使いません".format(key, cur or '-'))
            return
        remove = bool(c.get('remove'))
        value = c.get('value')
        if key == 'hud.mode':
            now_v = getattr(self.hud, 'mode', None) if self.hud is not None else None
        else:
            now_v = self.assist.cfg.get(key) if (self.assist is not None and key != 'throttle.mode') else None
        same = now_v == value
        if not same and isinstance(now_v, (int, float)) and isinstance(value, (int, float)) \
                and not isinstance(now_v, bool) and not isinstance(value, bool):
            same = abs(float(now_v) - float(value)) < 5e-5     # 0.1.61: VC コンソールは小数 4 桁に丸めて送る (#159)
        if not remove and now_v is not None and same:
            inp.settings[key] = value
            return      # 0.1.60: 今と同じ値は捨てる (print もしない)。コクピットが users/ に書く → VC コンソールが全部の行を入れ直す →
                        #   wx のイベントが後から届いて同じ値が何十本も返ってくると、そのたびに HUD のログを描き直して重くなる (見立て、#159)
        if remove:
            over = load_user_settings(inp.profile_path)
            if key in over:
                value = over[key]
                inp.settings[key] = value
            else:
                value = None
                inp.settings.pop(key, None)
        else:
            inp.settings[key] = value
        spec = [r for r in DRIVE_ASSIST_SETTINGS if r[0] == key]
        if key == 'hud.mode':
            self._apply_profile_hud_mode('VC コンソール')
            what = str(getattr(self.hud, 'mode', '-')).upper() if self.hud is not None else '-'
        elif key == 'hud.position':                       # 0.1.61: VC コンソールの「HUD の上下」(その場で効く。保存は VC コンソール)
            if self.hud is None:
                return
            if isinstance(value, dict):
                self.hud.apply_position(value, 'VC コンソール')
                self.hud.save_position()     # users/ の保存もそろえる (起動時は users/ がプロファイルより先に効くため。レビュー 2026-12-05)
            else:
                self.hud.reset_position()    # users/ の保存も消す
            what = '{} {:+.3f} M'.format(str(self.hud.center).upper(), self.hud._center_adj[self.hud.center][1])
        elif key == 'hud.indicators':                    # 0.1.61: 自分で決める通知の段。次のフレームから効く
            what = '{} 個'.format(len(hud_indicator_defs(inp.settings)[0]))
        elif any(r[0] == key for r in STARTUP_SETTINGS):   # 0.1.61: 起動時の設定は次の起動から
            inp.settings[key] = value
            print("[GUI] VC コンソールから: {} は次の起動から効きます (保存してください)".format(key))
            return
        elif spec and key != 'throttle.mode' and self.assist is not None:
            k, cname, kind, lo, hi, choices = spec[0]
            src = {k: value} if value is not None else {}
            self.assist.cfg[k] = _assist_setting(src, k, globals()[cname], kind, lo, hi, choices, where='VC コンソール')
            self.assist._item_cache = {}
            self.assist.brake_cfg = self.assist.cfg
            what = config_value_text(k, self.assist.cfg[k])
        else:
            print("[GUI] VC コンソールから: {} はその場では変えられません。保存すると読み直して効きます".format(key))
            return
        print("[GUI] VC コンソールから: {} → {} (その場で使う。保存はまだ)".format(CONFIG_LABELS.get(key, key), what))
        if self.cfgmode.active:
            try:
                self.cfgmode._sync_right()         # 0.1.57: コンフィグ中なら、右の補助のパネルの今の値を作り直す
            except Exception as e:
                print("[Config] Warning: 補助のパネルを作り直せません: {}".format(e))

    def _make_drive_assist(self):
        """(0.1.42) DriveAssist をプロファイルの settings から作る。前のものがクルーズ中なら切って、スロットルをその値から続ける。
        B モードなら SL0 / SL1 の元の割り当てを外す。作れなければ設定なし ([CONFIG] の値) で作る。"""
        old = self.assist
        if old is not None:
            if old.cruise_on:
                print("[Cruise] プロファイルを切り替えたのでクルーズを切ります")
                self._throttle_lever_to(old.cruise_target())
            self._drive_buttons(old.release())
        settings = self.inputs.settings if self.inputs is not None else {}
        try:
            self.assist = DriveAssist(settings)
        except Exception as e:
            print("[Assist] Warning: プロファイルの設定でブレーキとクルーズを作れません。[CONFIG] の値で作ります: {}".format(e))
            self.assist = DriveAssist({})
        self._claimed_axes = set()
        if self.assist.cfg['throttle.mode'] == 'B':
            self._claim_axes(['HID_USAGE_SL0', 'HID_USAGE_SL1'], 'スロットル B モード')
        print(self.assist.summary())

    def _claim_axes(self, axes, why):
        """(0.1.42) DriveAssist が書く軸の、元の 'vjoy_axis' の割り当てを外す (1 つの軸につき 1 回)。"""
        new = [a for a in axes if a not in self._claimed_axes]
        if not new:
            return
        self._claimed_axes.update(new)
        if self.inputs is not None:
            self.inputs.drop_axis_bindings(new, why)

    def _throttle_lever_to(self, value):
        """(0.1.42) スロットルの値を value (0〜1) にして、つかみ直しの基準も合わせる (クルーズを切ったときに出力が跳ばないように)。"""
        t = getattr(self, 'throttle_z', None)
        if t is None:
            return
        t.throttle_z = max(0.0, min(1.0, float(value))) * t.size
        t.throttle_relative_zeroed = False          # 次の更新で、今の手の位置を基準にし直す
        t._last_delta = 0.0
        t._limiter_bypassed = t.throttle_z > t.size * THROTTLE_ACCEL_LIMIT_RATIO   # リミッターの所で止めない

    def _panel_and_config_frame(self, left_ctr, right_ctr):
        """(0.1.43) 両スティックの出入りの操作、コンフィグモード、ゲームのパネルの選びを、この順に進める。"""
        if self.inputs is None:
            return
        lx, ly = float(getattr(left_ctr, 'trackpadX', 0.0)), float(getattr(left_ctr, 'trackpadY', 0.0))
        rx, ry = float(getattr(right_ctr, 'trackpadX', 0.0)), float(getattr(right_ctr, 'trackpadY', 0.0))
        self._panel_stick_xy = {'left_game': (lx, ly), 'right_game': (rx, ry)}     # 0.1.61: パネルの点 (◎) 用
        now = time.time()
        if not self._user_applied and self.hud is not None and getattr(self.hud, 'initialized', False):
            self._user_applied = True
            us = load_user_settings(None)
            self._apply_profile_hud_mode('起動時')          # 0.1.55: プロファイル → vc_user.json → 既定
            self._apply_profile_hud_position('起動時')      # 0.1.56: 位置も同じ順
        g = self.cfgmode.gesture.frame(lx, ly, rx, ry, now, allowed=not self.is_pov_mode)
        if g == 'toggle' or (self._config_request and not self.cfgmode.active):
            if self._config_request:
                self.cfgmode.gesture.state = 'wait'      # トリガーで入ったときも、スティックを戻すまで選ばない
            self._config_request = False
            self.cfgmode.toggle()
        self._config_request = False
        frozen = self.cfgmode.gesture.frozen
        self.inputs.panel_frozen = frozen
        if self.cfgmode.active:
            if not frozen:
                self.cfgmode.frame(lx, ly, rx, ry, now)
            else:
                self.cfgmode.reset_tilt()                 # 0.1.45
            return
        right_ok = not self.is_pov_mode                               # 0.1.33: 十字キーモードの間、右パネルは動かない
        if RIGHT_PANEL_BLOCKED_BY_LEFT and math.hypot(lx, ly) >= float(assist_cfg(self, 'panel.stick_deadzone', PANEL_STICK_DEADZONE)):
            right_ok = False                                          # 0.1.43: 左スティックを倒している間は右パネルを動かさない (01 の 3.4)
        self.inputs.update_panel_selection(lx, ly, rx, ry, right_enabled=right_ok)

    def _drive_buttons(self, changes):
        for num, on in changes:
            try:
                if self.bus is not None:
                    self.bus.set_button(num, on, 'brake')
                else:
                    self.device.set_button(num, on)
            except Exception as e:
                print("[Brake] Warning: vJoy ボタン {} を{}せん: {}".format(num, '押せま' if on else '離せま', e))

    def _drive_frame(self, lever):
        """(0.1.42) 毎フレーム: ブレーキの量を進め、クルーズとブレーキを入れたスロットルの出力を vJoy に書く。
        返り値 = DriveAssist.throttle_outputs() の結果 (HUD の値に使う)。"""
        a = self.assist
        now = time.time()
        value, active, args = None, False, None
        if self.inputs is not None:
            side, row = self.inputs.panel_brake_item()
            if row is not None:
                hand = 'left' if side == 'left_game' else 'right'
                value = self.inputs.values.get(hand + '.trigger_value')
                active = True
                args = row.get('args')
        if getattr(self, 'cfgmode', None) is not None and self.cfgmode.active:
            value, active, args = None, False, None   # 0.1.43: コンフィグ中はブレーキを効かせない (トリガーはメニューに使う)
        a.brake_frame(value, active, args, now)
        to, text = a.adjust_grab(self.throttle_z.throttle_grabbed)   # 0.1.43: クルーズ中の一時調整
        if to == 'set':
            print("[Cruise] " + a.adjust_set(self.throttle_z.x))
        elif to is not None:
            self._throttle_lever_to(to)
            if text:
                print("[Cruise] " + text)
        msg = a.check_move(self.throttle_z.x, self.throttle_z.throttle_grabbed)
        if msg:
            print("[Cruise] " + msg)
        for ev in a.pop_events():
            if ev[0] == 'lever_to':
                self._throttle_lever_to(ev[1])
        self.throttle_z.cruise_active = a.cruise_on
        sens = a.cfg['throttle.sensitivity']               # 0.1.52: クルーズ中は稼働距離を短くできる (標準 / C で別々)
        if a.cruise_on:
            cut = a.cfg['cruise.travel_cut_center'] if a.cruise_center else a.cfg['cruise.travel_cut']
            sens = sens / max(0.1, 1.0 - float(cut) / 100.0)
        self.throttle_z.set_sensitivity(sens)
        self.throttle_z.accel_threshold = a.cfg['throttle.accel_threshold']   # 0.1.47
        self.cruise_center = a.cruise_center
        out = a.throttle_outputs(self.throttle_z.x)
        tadz, tbuf = a.cfg['throttle.anti_deadzone'], a.cfg['stick.adz_buffer']
        if tadz > 0.0:                                  # 0.1.45: スロットルのアンチデッドゾーン (RZ と B モードのアクセル)
            out['rz'] = anti_deadzone_one_sided(out['rz'], tadz, tbuf)
            if out['sl0'] is not None:
                out['sl0'] = anti_deadzone_one_sided(out['sl0'], tadz, tbuf)
        self.device.set_axis(HID_USAGE_RZ, self._clamp_vjoy(out['rz'] * 0x8000))
        if out['sl0'] is not None:
            self.device.set_axis(HID_USAGE_SL0, self._clamp_vjoy(out['sl0'] * 0x8000))
        if out['sl1'] is not None:
            self.device.set_axis(HID_USAGE_SL1, self._clamp_vjoy(out['sl1'] * 0x8000))
        if out['axis'] is not None:
            axis, v = out['axis']
            self._claim_axes([axis], 'ブレーキの軸')
            self.device.set_axis(globals()[axis], self._clamp_vjoy(v * 0x8000))
        self._drive_buttons(out['buttons'])
        return out

    def _hud_indicators_frame(self, now):
        """(0.1.61) 自分で決める通知の段 ('hud.indicators') の (文字のリスト, 出すかのリスト)。
        見張るもの: 項目の buttons (vJoy に出したボタン) と、パネルの項目の "hud" (label か id)。
        'pulse' = 押している間 + sec 秒、'toggle' = 押すたびに切り替え。一覧が変わったら状態を最初から。"""
        settings = self.inputs.settings if self.inputs is not None else {}
        raw = settings.get('hud.indicators', HUD_INDICATORS)
        sig = repr(raw)
        if getattr(self, '_ind_sig', None) != sig:
            self._ind_sig = sig
            self._ind_defs, warns = hud_indicator_defs(settings)
            self._ind_defs = self._ind_defs[:int(HUD_IND_SLOTS)]
            self._ind_state = [{'prev': False, 'until': 0.0, 'on': False} for _ in self._ind_defs]
            for w in warns:
                print("[HUD] Warning: {}".format(w))
            if self._ind_defs:
                print("[HUD] 通知の段: {}".format(' / '.join('{} ({})'.format(d['label'], d['mode']) for d in self._ind_defs)))
        labels, shown = [], []
        btn = self._vbtn_state or {}
        for d, st in zip(self._ind_defs, self._ind_state):
            pressed = any(btn.get(b) for b in d['buttons'])
            if not pressed and self.inputs is not None:
                pressed = self.inputs.hud_mark('ind:' + d['key'], now)
            if d['mode'] == 'toggle':
                if pressed and not st['prev']:
                    st['on'] = not st['on']
            else:
                if pressed:
                    st['until'] = now + d['sec']
                st['on'] = pressed or now < st['until']
            st['prev'] = pressed
            labels.append(d['label'])
            shown.append(st['on'])
        return labels, shown

    def _hud_hold(self, key, on, sec, now):
        """(0.1.42) HUD の印を、on が消えてから sec 秒残す。"""
        if on:
            self._hud_holds[key] = now + sec
            return True
        return now < self._hud_holds.get(key, 0.0)

    def _input_frame(self, left_ctr, right_ctr):
        """毎フレームの生の入力。InputLayer があればそこへ、無ければ 0.1.20 まで (VirtualPad.update が vJoy へ書く)。"""
        if self.inputs is None:
            return super().update(left_ctr, right_ctr)
        self._pad_feedback(left_ctr, right_ctr)
        self.inputs.frame(left_ctr, right_ctr)

    def _pad_feedback(self, left_ctr, right_ctr):
        """VirtualPad.update の vJoy に書かない部分 (スティックの位置を覚える、区画が変わったときの振動) を同じ順で行う。"""
        self.trackpadLX = left_ctr.trackpadX
        self.trackpadLY = left_ctr.trackpadY
        haptic_pulse_strength = 1000
        left_zone = self._get_zone(self.trackpadLX, self.trackpadLY)
        crossed = self._check_zone_change(left_zone, self.previous_left_zone)
        self.previous_left_zone = left_zone
        if crossed:
            openvr.VRSystem().triggerHapticPulse(left_ctr.id, 0, haptic_pulse_strength)
        self.trackpadRX = right_ctr.trackpadX
        self.trackpadRY = right_ctr.trackpadY
        right_zone = self._get_zone(self.trackpadRX, self.trackpadRY)
        crossed = self._check_zone_change(right_zone, self.previous_right_zone)
        self.previous_right_zone = right_zone
        if crossed:
            openvr.VRSystem().triggerHapticPulse(right_ctr.id, 0, haptic_pulse_strength)

    def set_trigger_touch_left(self):
        if self.inputs is None:
            return super().set_trigger_touch_left()
        self.inputs.set('left.trigger_touch', True)

    def set_trigger_touch_right(self):
        if self.inputs is None:
            return super().set_trigger_touch_right()
        self.inputs.set('right.trigger_touch', True)

    def set_trigger_untouch_left(self):
        if self.inputs is None:
            return super().set_trigger_untouch_left()
        self.inputs.set('left.trigger_touch', False)

    def set_trigger_untouch_right(self):
        if self.inputs is None:
            return super().set_trigger_untouch_right()
        self.inputs.set('right.trigger_touch', False)

    def set_cece27(self, state):
        self.is_cece27_active = bool(state)

    def set_hud_swap_yaw_roll(self, state):
        self.hud_swap_yaw_roll = bool(state)

    def _clamp_vjoy(self, value):
        return max(0, min(0x8000, int(value)))

    @property
    def joystick_grabbed(self):
        try:
            return self._joystick_grabbed
        except AttributeError:
            return False

    @joystick_grabbed.setter
    def joystick_grabbed(self, x):
        self._joystick_grabbed = bool(x)
        if x:
            self.grabbable_x.grabbed()
            self.grabbable_y.grabbed()
            self.grabbable_z.grabbed()
        else:
            self.grabbable_x.ungrabbed()
            self.grabbable_y.ungrabbed()
            self.grabbable_z.ungrabbed()

            self.grabbable_x.reset_to_center()
            self.grabbable_y.reset_to_center()
            self.grabbable_z.reset_to_center()
            self.grab_base_q = None

    def set_trackpad_touch_left(self):
        self.left_touchpad_touched = True

    def set_trackpad_untouch_left(self):
        self.left_touchpad_touched = False

    def set_trackpad_touch_right(self):
        self.right_touchpad_touched = True

    def set_trackpad_untouch_right(self):
        self.right_touchpad_touched = False

    def set_button_touch(self, button, hand):
        if hand == 'left':
            self.left_touched_buttons.add(button)
        elif hand == 'right':
            self.right_touched_buttons.add(button)

    def set_button_untouch(self, button, hand):
        if hand == 'left':
            self.left_touched_buttons.discard(button)
        elif hand == 'right':
            self.right_touched_buttons.discard(button)

    def set_touch_mask(self, hand, mask):
        if hand == 'left':
            self.left_touch_mask = int(mask)
        elif hand == 'right':
            self.right_touch_mask = int(mask)

    def _is_left_touched(self, button_id):
        if button_id in self.left_touched_buttons:
            return True
        return bool((self.left_touch_mask >> button_id) & 1)

    def set_button_press(self, button, hand):
        if self.inputs is not None:
            self.inputs.button_event(hand, button, True)
        else:
            super().set_button_press(button, hand)
        if hand == 'left':
            if button == openvr.k_EButton_Grip:
                self.throttle_z.grabbed()
                self.throttle_x.grabbed()
                self.throttle_y.grabbed()
            elif button == openvr.k_EButton_ApplicationMenu:
                self.left_app_menu_pressed = True

        if hand == 'right' and button == openvr.k_EButton_Grip:
            if self.config.joystick_grabbing_switch:
                self.joystick_grabbed = not self.joystick_grabbed
            else:
                self.joystick_grabbed = True

    def set_button_unpress(self, button, hand):
        if self.inputs is not None:
            self.inputs.button_event(hand, button, False)
        else:
            super().set_button_unpress(button, hand)
        if hand == 'left':
            if button == openvr.k_EButton_Grip:
                self.throttle_z.ungrabbed()
                self.throttle_x.ungrabbed()
                self.throttle_y.ungrabbed()
            elif button == openvr.k_EButton_ApplicationMenu:
                self.left_app_menu_pressed = False

        if hand == 'right' and button == openvr.k_EButton_Grip and (not self.config.joystick_grabbing_switch):
            self.joystick_grabbed = False

    def _view_rxry(self, thr_x, thr_y):
        """(0.1.47) vJoy の RX / RY に出す値 (0〜1)。VIEW (命令 'view') の間は頭の向き、それ以外はスロットル
        ('throttle.rxry_output' が false なら中央 0.5)。頭の向きが取れないフレームは、最後に取れた値を使う。"""
        a = getattr(self, 'assist', None)
        c = a.cfg if a is not None else {}
        if c.get('throttle.rxry_output', THROTTLE_RXRY_OUTPUT):
            rx, ry = thr_x, thr_y
        else:
            rx, ry = 0.5, 0.5
        if getattr(self, '_view_center_holders', None):
            self._view_last = None
            return 0.5, 0.5                              # 0.1.48: VIEW のダブルクリックのボタンを押している間は中央
        if not getattr(self, '_view_holders', None):
            self._view_last = None
            return rx, ry
        ang = self._view_angles(c.get('view.ref', VIEW_REF))
        if ang is None:
            ang = getattr(self, '_view_last', None)
            if ang is None:
                return 0.5, 0.5
        self._view_last = ang
        dz = float(c.get('view.deadzone_deg', VIEW_DEADZONE_DEG))

        def axis(deg, rng, inv):
            a_ = abs(deg)
            if a_ <= dz:
                return 0.5
            v = min(1.0, (a_ - dz) / max(1e-6, float(rng) - dz))
            v = v if deg > 0 else -v
            return 0.5 + (-v if inv else v) / 2.0

        return (axis(ang[0], c.get('view.range_yaw_deg', VIEW_RANGE_YAW_DEG), c.get('view.invert_x', VIEW_INVERT_X)),
                axis(ang[1], c.get('view.range_pitch_deg', VIEW_RANGE_PITCH_DEG), c.get('view.invert_y', VIEW_INVERT_Y)))

    def _view_angles(self, ref):
        """(0.1.47) 頭の向きの (左右, 上下) [度] (右 +、上 +)。ref = 'room' はルームの正面 (シート座標の -Z) から、
        'hud' は基準の目から HUD の中心 (部品のまとまりの真ん中) を見た向きから。取れなければ None。"""
        try:
            p = _read_head_pose(0.0)
        except Exception as e:
            if not getattr(self, '_view_warned', False):
                self._view_warned = True
                print("[View] Warning: 頭の向きを読めません: {}".format(e))
            return None
        if p is None:
            return None
        rot = p[1]
        fx, fy, fz = -rot[0][2], -rot[1][2], -rot[2][2]           # 頭の正面 (頭の座標の -Z) をシート座標で
        yaw = math.degrees(math.atan2(fx, -fz))
        pitch = math.degrees(math.atan2(fy, math.hypot(fx, fz)))
        hud = self.hud
        if ref == 'hud' and hud is not None:
            try:
                e0 = hud._base_eye()
                lay = hud.layout
                wc = getattr(lay, 'core_center', None) or lay.window_center
                cx, cy, cz = hud.x + wc[0] * hud.mpp, hud.y - wc[1] * hud.mpp, hud.z
                dx, dy, dz_ = cx - e0[0], cy - e0[1], cz - e0[2]
                yaw -= math.degrees(math.atan2(dx, -dz_))
                pitch -= math.degrees(math.atan2(dy, math.hypot(dx, dz_)))
            except Exception as e:
                if not getattr(self, '_view_hud_warned', False):
                    self._view_hud_warned = True
                    print("[View] Warning: HUD の中心の向きが取れないので、ルームの正面を基準にします: {}".format(e))
        yaw = (yaw + 180.0) % 360.0 - 180.0
        return (yaw, pitch)

    def _adz_axes(self, x, y, z):
        """(0.1.45) 操縦桿の 3 軸にアンチデッドゾーンをかける (DriveAssist の設定。無ければそのまま)。
        (0.1.47) その前にデッドゾーン (stick.deadzone_x/y/z) をかける。(0.1.49) デッドゾーンのあとに出力ランプ (stick.ramp_*)。
        どれも軸ごとに別々 (他の軸の倒し方によらない)。"""
        a = getattr(self, 'assist', None)
        if a is None:
            return x, y, z
        c = a.cfg
        x = deadzone_centered(x, c['stick.deadzone_x'])
        y = deadzone_centered(y, c['stick.deadzone_y'])
        z = deadzone_centered(z, c['stick.deadzone_z'])
        x = ramp_centered(x, c['stick.ramp_min_x'], c['stick.ramp_max_x'])   # 0.1.49: 出力ランプ (ロールとピッチ)
        y = ramp_centered(y, c['stick.ramp_min_y'], c['stick.ramp_max_y'])
        buf = c['stick.adz_buffer']
        return (anti_deadzone_centered(x, c['stick.anti_deadzone_x'], buf),
                anti_deadzone_centered(y, c['stick.anti_deadzone_y'], buf),
                anti_deadzone_centered(z, c['stick.anti_deadzone_z'], buf))

    def _update_joystick_normal(self, axisX, axisY, axisZ):
        axisX, axisY, axisZ = self._adz_axes(axisX, axisY, axisZ)   # 0.1.45
        vx = self._clamp_vjoy(axisX * 0x8000)
        vy = self._clamp_vjoy(axisY * 0x8000)
        vz = self._clamp_vjoy(axisZ * 0x8000)
        self.device.set_axis(HID_USAGE_X, vx)
        self.device.set_axis(HID_USAGE_Y, vy)
        self.device.set_axis(HID_USAGE_Z, vz)
        return vx / float(0x8000), vy / float(0x8000), vz / float(0x8000)

    def _update_grabbable_joystick(self, axisX, axisY, axisZ):
        self.grabbable_x.update(axisX)
        self.grabbable_y.update(axisY)
        self.grabbable_z.update(axisZ)

        ox, oy, oz = self._adz_axes(self.grabbable_x.x, self.grabbable_y.x, self.grabbable_z.x)   # 0.1.45
        self.device.set_axis(HID_USAGE_X, self._clamp_vjoy(ox * 0x8000))
        self.device.set_axis(HID_USAGE_Y, self._clamp_vjoy(oy * 0x8000))
        self.device.set_axis(HID_USAGE_Z, self._clamp_vjoy(oz * 0x8000))
        return ox, oy, oz

    def _out_button(self, b_id, value, source):
        """経路 source の名前を付けて vJoy のボタンを出す (バスが無いときは 0.1.18 までと同じ直接書き込み)。"""
        if self.bus is not None:
            return self.bus.set_button(b_id, value, source)
        return self.device.set_button(b_id, value)

    def _set_pov(self, value, pov_id=1):
        if hasattr(self.device, 'set_cont_pov'):
            self.device.set_cont_pov(value, pov_id)
        elif hasattr(self.device, '_sdk') and hasattr(self.device._sdk, 'SetContPov'):
            self.device._sdk.SetContPov(int(value), self.device.rID, int(pov_id))

    def _update_pad_and_pov(self, left_ctr, right_ctr):
        if POV_MODE_NEEDS_EXTRA_TOUCH:
            # (0.1.40) 左スティックのタッチ + Y ボタンのタッチ の両方で十字キーモード (スティックのタッチだけでは入らない)
            stick_touch = self.left_touchpad_touched or any(self._is_left_touched(i) for i in self.pov_touch_ids)
            extra_touch = any(self._is_left_touched(i) for i in POV_MODE_EXTRA_TOUCH_IDS)
            povtouchfind = bool(stick_touch and extra_touch)
        else:
            povtouchfind = (
                self.left_app_menu_pressed
                or (openvr.k_EButton_ApplicationMenu in self.left_touched_buttons)
                or self.left_touchpad_touched
                or any(self._is_left_touched(i) for i in self.pov_touch_ids)
            )

        is_pov_mode = (povtouchfind != self.joysticknotouchpov)
        self.is_pov_mode = is_pov_mode
        rx = getattr(right_ctr, 'trackpadX', 0.0)
        ry = getattr(right_ctr, 'trackpadY', 0.0)
        direction = self.dpad.update(rx, ry)

        if self.inputs is not None:
            # 0.1.22: 名前つきの入力にして、割り当て ('vjoy_dpad') から出す。変わったときだけ命令が呼ばれる
            self.inputs.set('left.pov_mode', bool(is_pov_mode))
            self.inputs.set('right.stick_dir', direction)
            return
        self._dpad_output(is_pov_mode, direction, 'dpad')

    def _dpad_output(self, is_pov_mode, direction, source, pov_buttons=None, pov_id=1):
        if pov_buttons is not None and len(pov_buttons) == 0:   # 0.1.45: ボタンを出さない設定 (POV だけ)
            angle = {8: 0, 9: 4500, 6: 9000, 3: 13500, 2: 18000, 1: 22500, 4: 27000, 7: 31500}.get(direction, -1)
            if direction == 5 or not is_pov_mode:
                angle = -1
            self._dpad_dbg_out = str(angle) if angle >= 0 else '-'
            self._set_pov(angle, pov_id)
            return
        """十字キーを vJoy に出す (0.1.21 までの _update_pad_and_pov の後半そのまま)。
        direction はテンキーの並び (5 = 中立)。POV モードなら POV pov_id に角度、違えば pov_buttons (上 下 左 右) を押す。
        0.1.22 から InputLayer の命令 'vjoy_dpad' が呼ぶ (InputLayer が無いときは毎フレーム 'dpad' 経路で呼ぶ)。"""
        if pov_buttons is None:
            pov_buttons = self.pov_buttons
        if direction == 5:
            self._dpad_dbg_out = '-'
            for b_id in pov_buttons:
                self._out_button(b_id, False, source)
            self._set_pov(-1, pov_id)
            return

        if is_pov_mode:
            for b_id in pov_buttons:
                self._out_button(b_id, False, source)

            pov_angle_map = {
                8: 0, 9: 4500, 6: 9000, 3: 13500,
                2: 18000, 1: 22500, 4: 27000, 7: 31500,
            }
            angle = pov_angle_map.get(direction, -1)
            self._dpad_dbg_out = str(angle)
            self._set_pov(angle, pov_id)
        else:
            self._set_pov(-1, pov_id)
            btn_up, btn_down, btn_left, btn_right = pov_buttons
            button_map = {
                8: [btn_up],
                6: [btn_right],
                2: [btn_down],
                4: [btn_left],
            }
            active_buttons = button_map.get(direction, [])
            self._dpad_dbg_out = ' '.join(str(b) for b in active_buttons) if active_buttons else 'NONE'
            for b_id in pov_buttons:
                self._out_button(b_id, b_id in active_buttons, source)

    def _load_pivot_file(self):
        try:
            if os.path.exists(THROTTLE_PIVOT_FILE):
                with open(THROTTLE_PIVOT_FILE, 'r', encoding='utf-8') as f:
                    o = json.load(f)['offset']
                self.throttle_pivot_offset = (float(o[0]), float(o[1]), float(o[2]))
                self._pivot_source = 'file'
                print("[Throttle] 計測済みオフセットを読込: {}".format(self.throttle_pivot_offset))
        except Exception as e:
            print("[Throttle] throttle_pivot.json の読込に失敗: {}".format(e))

    def _save_pivot_file(self):
        try:
            with open(THROTTLE_PIVOT_FILE, 'w', encoding='utf-8') as f:
                json.dump({'offset': list(self.throttle_pivot_offset)}, f)
        except Exception as e:
            print("[Throttle] throttle_pivot.json の保存に失敗: {}".format(e))

    def _haptic_pulse(self, ctr, strength, pulses=1, interval=0.012):
        """(0.1.26) トリガーの半押しの合図の振動。0.1.27: pulses 回続けて出す (2 回目以降はタイマー)。失敗しても止めない。"""
        try:
            idx = _device_index(ctr)
            us = int(max(0, min(3999, strength)))
            openvr.VRSystem().triggerHapticPulse(idx, 0, us)
            for n in range(1, int(pulses)):
                threading.Timer(interval * n, self._haptic_pulse_later, (idx, us)).start()
        except Exception as e:
            if not getattr(self, '_haptic_pulse_warned', False):
                self._haptic_pulse_warned = True
                print("[Input] Warning: トリガーの振動に失敗しました (以後は出しません): {}".format(e))

    def _haptic_pulse_later(self, idx, us):
        try:
            openvr.VRSystem().triggerHapticPulse(idx, 0, us)
        except Exception:
            pass

    def _haptic(self, ctr, times=1):
        """振動パルス。2回目以降はタイマーで遅らせ、60Hzのループを止めない。"""
        try:
            idx = _device_index(ctr)
            for n in range(times):
                if n == 0:
                    openvr.VRSystem().triggerHapticPulse(idx, 0, 3000)
                else:
                    threading.Timer(0.25 * n, lambda: openvr.VRSystem().triggerHapticPulse(idx, 0, 3000)).start()
        except Exception:
            pass

    # ---------------------------------------------------------------- デバッグコマンド
    # キーボード以外 (SteamVR Wheel のメニューやコントローラーの操作など) からも同じ名前で呼べるようにしてある:
    #     joystick.debug_command('hud_stats')
    # 呼ぶのは Joystick.update() と同じスレッドから (今はキー入力もそこで処理している)。
    DEBUG_COMMANDS = [   # (名前, 説明)。並び順 = 一覧の表示順
        ('hud_recenter', "HUD 奥行き表示の基準の目の位置を今の頭の位置にする (0.1.47 から users/vc_user.json に保存。0.1.61: HUD_RECENTER_ENABLED が True のときだけ)"),
        ('hud_cycle_mode', "HUD の見せ方を 'fakefar' → 'far' → 'plate' の順に切り替える"),
        ('hud_stats', "HUD の統計を 5 秒ごとに表示 / やめる"),
        ('hud_diagnose', "頭の姿勢の届き方を 3 秒測る"),
        ('hud_shift_switch_vsync', "'fakefar' のずらしの切り替えを、コピー完了から 0→1→2→3 vsync 後に"),
        ('hud_shift_vsync_target', "'fakefar' のずらしの予測を「次に合成される画面が光る時刻」/「一定時間先」で切り替え"),
        ('hud_predict_down', "頭の位置の予測に足す時間を -2ms"),
        ('hud_predict_up', "頭の位置の予測に足す時間を +2ms"),
        ('hud_predict_reset', "頭の位置の予測に足す時間を 0 に戻す"),
        ('pivot_calibration', "左手首のピボット計測を予約 / 取り消し (throttle_pivot.json に保存)"),
        ('hud_log_cycle', "HUD のデバッグログ (操作インジゲータの上) を 普通 → 大きく → 隠す の順に切り替える"),
        ('hud_log_toggle', "HUD のデバッグログを隠す / 出す (出すときは隠す前の大きさ)"),
        ('hud_log_clear', "HUD のデバッグログを消す (コンソールの表示はそのまま)"),
        ('version', "システム名とバージョンを表示する (コンソール + HUD の中央に大きく)"),
        ('input_profile_next', "入力の仮想化: profiles/ の中の次のプロファイル (割り当てとトリガーの設定) に切り替える"),
        ('trigger_test', "入力の仮想化: トリガーの確かめ用の仮の割り当てを なし → 引き切りだけ → 半押しと引き切り の順に (ゲームへは出さない。[TRG] のログ)"),
        ('bus_status', "入力の仮想化: 出力のバス (InputBus) と InputLayer の今の状態を 1 回表示する (押下中のボタンと経路、軸、POV、書き込み回数、押している入力)"),
        ('drive_status', "(0.1.42) ブレーキとクルーズとスロットルの出し方 (DriveAssist) の今の設定と状態を 1 回表示する"),
        ('button_log', "(0.1.45) コントローラーのボタンを押すたびに [BTN] の行 (SteamVR の番号と入力の名前) を出す / やめる"),
        ('dpad_debug', "Q29-3 調査用: スティックと VirtualDPad の数値の段を出す / 隠す"),
        ('dpad_log', "Q29-3 調査用: VirtualDPad の方向が変わるたびの [DPAD] の1行ログを出す / 止める"),
        ('hud_late_shift_toggle', "HUD 揺れ調査用: 'fakefar' のずらし (HUD_LATE_SHIFT) を入 / 切"),
        ('hud_texture_freeze', "HUD 揺れ調査用: 'fakefar' の絵の描き直しを 通常 → 240 → 120 → 80 → 60 → 40 → 20 → 10 → 5 → 1 回/秒 に絞る (ずらしはそのまま)"),
        ('hud_jitter_csv', "HUD 揺れ調査用: 1枚ごとの時刻とずらし量の CSV の記録を始める / 止める"),
        ('hud_pose_thread', "検証用: 位置の計算を別スレッドで 切 → 姿勢だけ → 全部 (写し方・拡大縮小・ずらしも。描く側は読むだけ)"),
        ('hud_fixed_ref', "検証用: 'fakefar' の絵を基準の目の形で描き、頭の動きはずらしで直す (入 / 切)"),
        ('hud_crosshair', "検証用: 基準の目の真正面 (HUD の中心) の十字線を出す / 隠す"),
        ('hud_center_toggle', "HUD の中心を 低い位置 (フラットのゲーム向け) ⇔ 目の真正面 (SACC と同じ) に切り替える"),
        ('hud_center_down', "HUD を少し下へ (HUD_CENTER_NUDGE_M。0.1.47 から users/vc_user.json に保存)"),
        ('hud_center_up', "HUD を少し上へ (同上)"),
        ('hud_position_reset', "(0.1.47) 保存した HUD の位置 (上下・中心・RECENTER の目) を消して [CONFIG] の値に戻す"),
    ]

    def debug_command(self, name):
        """
        デバッグコマンドを名前で実行する。知っている名前なら True、知らなければ False (一覧を表示)。
        キーボード (DEBUG_KEYMAP) も、将来の SteamVR Wheel からの操作も、ここを通す。
        """
        hud = self.hud
        if name == 'hud_recenter' and not HUD_RECENTER_ENABLED:
            print("[HUD] RECENTER は使わない設定です (HUD_RECENTER_ENABLED)。上下は HUD UP / DOWN か VC コンソールで合わせてください")
        elif name == 'hud_recenter':
            if hud is not None and hasattr(hud, 'recenter_depth'):
                hud.recenter_depth()
                print("[HUD] 視差の基準を今の頭の位置にしました")
        elif name == 'hud_cycle_mode':
            if hud is not None:
                hud.cycle_mode()
        elif name == 'hud_stats':
            if hud is not None:
                hud.toggle_stats()
        elif name == 'hud_diagnose':
            hud_tracking_diagnose()
        elif name == 'hud_shift_switch_vsync':
            hud_cycle_shift_switch_vsync()
        elif name == 'hud_shift_vsync_target':
            hud_toggle_shift_vsync_target()
        elif name == 'hud_predict_down':
            hud_adjust_predict_extra(-0.002)
        elif name == 'hud_predict_up':
            hud_adjust_predict_extra(0.002)
        elif name == 'hud_predict_reset':
            hud_adjust_predict_extra(None)
        elif name == 'pivot_calibration':
            if self._cal_phase is None:
                self._cal_phase = 'wait'
                self._cal_t = time.time()
                print("[Throttle] 計測予約: {:.0f}秒後に開始します。左コントローラーを持ってください".format(PIVOT_CAL_DELAY_SEC))
            else:
                self._cal_phase = None
                self._pivot_cal = None
                print("[Throttle] 計測をキャンセルしました")
        elif name == 'hud_log_cycle':
            m = HUD_LOG.cycle()
            print("[HUD] デバッグログ: {}".format({'normal': "普通", 'large': "大きく", 'hidden': "隠す"}.get(m, m)))
        elif name == 'hud_log_toggle':
            on = HUD_LOG.toggle()
            print("[HUD] デバッグログ: {}".format("出す" if on else "隠す"))
        elif name == 'hud_log_clear':
            HUD_LOG.clear()
        elif name == 'hud_debug_rows':                   # 0.1.46
            self.hud_debug_rows = not self.hud_debug_rows
            print("[HUD] デバッグ用の段: {}".format("出す" if self.hud_debug_rows else "隠す"))
        elif name == 'dpad_debug':
            self.dpad_debug_hud = not self.dpad_debug_hud
            print("[DPAD] 数値の段: {}".format("出す" if self.dpad_debug_hud else "隠す"))
        elif name == 'dpad_log':
            hud_toggle_dpad_log()
        elif name == 'hud_late_shift_toggle':
            hud_toggle_late_shift()
        elif name == 'hud_texture_freeze':
            hud_cycle_texture_freeze()
        elif name == 'hud_jitter_csv':
            hud_toggle_jitter_csv()
        elif name == 'hud_pose_thread':
            hud_toggle_pose_thread()
        elif name == 'hud_fixed_ref':
            hud_toggle_fixed_ref()
        elif name == 'hud_crosshair':
            hud_toggle_crosshair()
        elif name == 'hud_position_reset':
            if hud is not None and hasattr(hud, 'reset_position'):
                hud.reset_position()
        elif name == 'hud_center_toggle':
            if hud is not None and hasattr(hud, 'set_center'):
                hud.set_center('eye' if hud.center == 'low' else 'low')
        elif name in ('hud_center_down', 'hud_center_up'):
            if hud is not None and hasattr(hud, 'nudge_center'):
                hud.nudge_center(float(HUD_CENTER_NUDGE_M) * (1.0 if name == 'hud_center_up' else -1.0))
        elif name == 'input_profile_next':
            self.input_profile_next()
        elif name == 'trigger_test':
            if self.inputs is None:
                print("[TRG] InputLayer を使っていないので確かめられません (INPUT_BINDINGS_ENABLED = False)")
            else:
                self.inputs.cycle_trigger_test()
        elif name == 'drive_status':
            for line in self.assist.status_lines():
                print(line)
        elif name == 'bus_status':
            if self.bus is None:
                print("[Bus] InputBus は使っていません (INPUT_BUS_ENABLED = False)。直接書き込みです")
            else:
                for line in self.bus.status_lines():
                    print(line)
            if self.inputs is None:
                print("[Input] InputLayer は使っていません (INPUT_BINDINGS_ENABLED = False か、バスが無い)")
            else:
                for line in self.inputs.status_lines():
                    print(line)
        elif name == 'button_log':
            self._button_log = not getattr(self, '_button_log', False)
            print("[Debug] ボタンのログ ([BTN]): {}".format('オン (押すと番号と名前を出す)' if self._button_log else 'オフ'))
        elif name == 'version':
            print(app_version_text())
            if hud is not None and hasattr(hud, 'show_splash'):
                hud.show_splash()
        else:
            print("[Debug] 知らないコマンド '{}'。使えるもの: {}".format(
                name, ', '.join(n for n, _ in self.DEBUG_COMMANDS)))
            return False
        return True

    def vc_quit(self):
        """(0.1.44) VC コンソールの「終了」: 押しているボタンを離し、コンソールの窓を出してから、プロセスを終える。"""
        print("[GUI] VC コンソールから終了の命令。ボタンを離して終了します")
        try:
            if self.inputs is not None:
                self.inputs.release_panel_buttons()
                self.inputs.config_mode = False
                self.inputs.release_all()
            if self.assist is not None:
                self._drive_buttons(self.assist.release())
        except Exception as e:
            print("[GUI] Warning: 離すときに失敗: {}".format(e))
        console_window_show(True)
        try:
            openvr.shutdown()
        except Exception:
            pass
        import sys
        try:
            sys.stdout.flush()
        except Exception:
            pass
        os._exit(0)

    def debug_keys_on(self):
        """(0.1.45) コンソールのキーを使うか (users/vc_user.json の 'debug.keys'、無ければ DEBUG_KEYS_ENABLED)。"""
        v = getattr(self, '_debug_keys', None)
        if v is None:
            v = load_user_settings(None).get('debug.keys', DEBUG_KEYS_ENABLED)
            self._debug_keys = bool(v)
        return self._debug_keys

    def _poll_calibration_key(self):
        """コンソールのキーを DEBUG_KEYMAP でデバッグコマンドに変えて実行する (Windows のみ)。"""
        if msvcrt is None:
            return
        try:
            keymap = dict((str(k).lower(), c) for k, c in DEBUG_KEYMAP)
            on = self.debug_keys_on()
            while msvcrt.kbhit():
                ch = msvcrt.getwch()
                cmd = keymap.get(ch.lower())
                if cmd and on:
                    self.debug_command(cmd)
                elif cmd and not getattr(self, '_keys_off_said', False):
                    self._keys_off_said = True      # 0.1.45: 1 回だけ知らせる
                    print("[Debug] コンソールのキーは無効です (コンフィグの LOG ▸ KEYS か DEBUG_KEYS_ENABLED でオン)")
        except Exception as e:
            print("[Debug] キー入力の処理に失敗: {}: {}".format(type(e).__name__, e))

    def _tick_calibration(self, left_ctr):
        if self._cal_phase is None:
            return
        now = time.time()
        if self._cal_phase == 'wait' and now - self._cal_t >= PIVOT_CAL_DELAY_SEC:
            self._cal_phase = 'record'
            self._cal_t = now
            self.start_throttle_pivot_calibration()
            self._haptic(left_ctr, 1)
        elif self._cal_phase == 'record' and now - self._cal_t >= PIVOT_CAL_RECORD_SEC:
            self._cal_phase = None
            o = self.finish_throttle_pivot_calibration()
            if o is not None:
                self._pivot_source = 'file'
                self._save_pivot_file()
            self._haptic(left_ctr, 2)

    @staticmethod
    def _pose_matrix(ctr):
        try:
            return ctr.pose.mDeviceToAbsoluteTracking
        except Exception:
            return None

    def _left_throttle_inputs(self, left_ctr):
        """手首ピボット補正した (y, z)。行列が取れない/オフセット0なら従来どおり left_ctr.y / .z。"""
        y, z = left_ctr.y, left_ctr.z
        self._poll_calibration_key()
        self._tick_calibration(left_ctr)
        if self._pivot_source == 'constant' and THROTTLE_REF_COMPONENT and not self._component_tried:
            self._component_tried = True
            o = query_component_offset(left_ctr, THROTTLE_REF_COMPONENT)
            if o is not None:
                self.throttle_pivot_offset = o
                self._pivot_source = 'component'
                print("[Throttle] レンダーモデル部品 '{}' の位置をオフセットに採用: ({:.4f}, {:.4f}, {:.4f}) m".format(
                    THROTTLE_REF_COMPONENT, *o))
            else:
                print("[Throttle] 部品 '{}' を取得できないため、THROTTLE_PIVOT_OFFSET を使用します".format(THROTTLE_REF_COMPONENT))
        m = self._pose_matrix(left_ctr)
        if m is None:
            return y, z
        if self._pivot_cal is not None:
            self._pivot_cal.add(m)
        ox, oy, oz = self.throttle_pivot_offset
        if ox == 0.0 and oy == 0.0 and oz == 0.0:
            return y, z
        y += m[1][0] * ox + m[1][1] * oy + m[1][2] * oz
        z += m[2][0] * ox + m[2][1] * oy + m[2][2] * oz
        return y, z

    def start_throttle_pivot_calibration(self):
        self._pivot_cal = PivotCalibrator()
        print("[Throttle] ピボット計測開始: 左手首を支点に、縦・横・ひねりを大きめに{:.0f}秒回してください (腕は動かさない)".format(PIVOT_CAL_RECORD_SEC) + "")

    def finish_throttle_pivot_calibration(self, apply=True):
        cal, self._pivot_cal = self._pivot_cal, None
        if cal is None:
            print("[Throttle] 計測は開始されていません")
            return None
        o, msg = cal.solve()
        if o is None:
            print("[Throttle] ピボット計測失敗: {}".format(msg))
            return None
        print("[Throttle] ピボットオフセット = ({:.4f}, {:.4f}, {:.4f}) m  (固定するなら THROTTLE_PIVOT_OFFSET に記入)".format(*o))
        if apply:
            self.throttle_pivot_offset = o
        return o

    @staticmethod
    def _controller_heading(ctr):
        """コントローラーのローカルx軸(右側)を水平面に落とした向き[rad]。
        どんな持ち方でも右側の軸はおおむね水平なので、持ち方に依らない基準になる。"""
        m = Joystick._pose_matrix(ctr)
        if m is None:
            return 0.0
        try:
            return math.atan2(-m[2][0], m[0][0])
        except Exception:
            return 0.0

    def _stick_outputs(self, q_curr):
        """つかんだ姿勢からの回転を (pitch, roll, yaw) の 0..1 出力にする。
        ワールド座標の回転ベクトルは x=右(ピッチ) / y=上(ヨー) / z=手前(ロール)。
        以前は y を「roll」、z を「yaw」と呼んでいたが、実際は逆だった (出力先の振り分けは結果的に正しかった)。"""
        q_rel = q_curr.multiply(self.grab_base_q.conjugate())
        rx, ry, rz = q_rel.to_rotation_vector_deg()
        if JOY_ALIGN_TO_GRAB_HEADING:
            c, s = math.cos(self.grab_heading), math.sin(self.grab_heading)
            rx, rz = rx * c - rz * s, rx * s + rz * c      # 縦軸まわりに -heading 回して軸をそろえる
        a = getattr(self, 'assist', None)                   # 0.1.50: 角度の範囲は設定 stick.max_angle_x/y/z (無ければ属性)
        c = a.cfg if a is not None else {}
        mp = float(c.get('stick.max_angle_y', self.max_angle_pitch))
        mr = float(c.get('stick.max_angle_x', self.max_angle_roll))
        my = float(c.get('stick.max_angle_z', self.max_angle_yaw))
        pitch = max(0.0, min(1.0, 0.5 + rx / (2.0 * mp)))
        roll = max(0.0, min(1.0, 0.5 + rz / (2.0 * mr)))
        yaw = max(0.0, min(1.0, 0.5 + ry / (2.0 * my)))
        return pitch, roll, yaw

    def _log_row(self):
        if not JOY_LOG_CSV:
            return
        try:
            if self._log_fp is None:
                self._log_fp = open(JOY_LOG_CSV, 'w', encoding='utf-8')
                self._log_fp.write('t,axisX_roll,axisY_pitch,axisZ_yaw,throttle,pov_mode,bmark\n')
            ax, ay, az = self._hud_axes
            self._log_fp.write('{:.3f},{:.4f},{:.4f},{:.4f},{:.4f},{},{}\n'.format(
                time.time(), ax, ay, az, self.throttle_z.x, int(self.is_pov_mode), int(self.left_app_menu_pressed)))
        except Exception:
            pass

    def _dpad_debug_values(self, left_ctr, right_ctr):
        """Q29-3 調査用: 数値の段に渡す辞書。DPAD_DEBUG_HUD_HZ の回数だけ作り直す (それ以外は前の辞書 = 描き直さない)。"""
        now = time.time()
        if self._dpad_dbg_vals and now - self._dpad_dbg_time < 1.0 / max(1.0, float(DPAD_DEBUG_HUD_HZ)):
            return self._dpad_dbg_vals
        self._dpad_dbg_time = now
        try:
            lx = float(getattr(left_ctr, 'trackpadX', 0.0))
            ly = float(getattr(left_ctr, 'trackpadY', 0.0))
            rx = float(getattr(right_ctr, 'trackpadX', 0.0))
            ry = float(getattr(right_ctr, 'trackpadY', 0.0))
            dp = self.dpad
            ang = dp.dbg_angle
            edge = abs(((ang - 22.5) % 45.0) - 22.5)    # 8 区画の境目 (22.5 + 45n) までの角度
            edge = 22.5 - edge
            self._dpad_dbg_vals = {
                'lx': lx, 'ly': ly, 'lr': math.sqrt(lx * lx + ly * ly),
                'rx': rx, 'ry': ry, 'rr': math.sqrt(rx * rx + ry * ry), 'ra': math.degrees(math.atan2(ry, rx)),
                'dist': dp.dbg_dist, 'ang': ang, 'edge': edge, 'th': dp.dbg_threshold,
                'dir': dp.current_dir, 'mode': 'POV' if self.is_pov_mode else 'BTN', 'out': self._dpad_dbg_out,
                'chg': dp.dbg_changes, 'ms': (now - dp.dbg_change_time) * 1000.0,
            }
        except Exception as e:
            print("[DPAD] Warning: 数値を作れませんでした: {}".format(e))
        return self._dpad_dbg_vals

    def _panel_pos(self, side):
        """(0.1.37) パネルの中心の位置 [m]。PANEL_OVERLAY_POS が無ければ、HUD の窓の下の端から決める。"""
        if PANEL_OVERLAY_POS:
            return tuple(PANEL_OVERLAY_POS[side])
        cx, cy, cz = self.hud.plate_center()
        bottom = cy - self.hud.plate_h * self.hud.mpp / 2.0
        c = self.assist.cfg if getattr(self, 'assist', None) is not None else {}    # 0.1.52: プロファイル / コンフィグで変えられる
        y = bottom - float(c.get('panel.below_gap_m', PANEL_BELOW_HUD_GAP_M)) - float(c.get('panel.width_m', PANEL_OVERLAY_WIDTH_M)) / 2.0   # 0.1.61
        dx = float(c.get('panel.side_offset_m', PANEL_SIDE_OFFSET_M))
        return (cx - dx if side == 'left_game' else cx + dx, y, cz)

    def _hud_window_frame(self):
        """(0.1.60) 'hud.window_scale' / 'hud.window_width_scale' (プロファイル・GUI・コンフィグ) が変わったら覗く窓に渡す。"""
        hud = getattr(self, 'hud', None)
        if hud is None or not getattr(hud, 'initialized', False):
            return
        c = self.assist.cfg if getattr(self, 'assist', None) is not None else {}
        try:
            v = (float(c.get('hud.window_scale', HUD_WINDOW_SCALE)), float(c.get('hud.window_width_scale', HUD_WINDOW_WIDTH_SCALE)))
        except (TypeError, ValueError):
            return
        if v != getattr(self, '_hud_window_sent', None):
            if getattr(self, '_hud_window_sent', None) is not None or v != (float(HUD_WINDOW_SCALE), float(HUD_WINDOW_WIDTH_SCALE)):
                hud.set_window_scale(v[0], v[1])
            self._hud_window_sent = v

    def _panel_pings(self, ps):
        """(0.1.61) ping (台形) を出す項目 {スロット: 色}。今はクルーズだけ: 'command': 'cruise' の項目に、クルーズが入っている間
        (標準 = PANEL_PING_COLOR、センター = PANEL_PING_COLOR_CENTER)。ほかの命令のオン / オフは、まだ持っていない。"""
        a = getattr(self, 'assist', None)
        if a is None or not getattr(a, 'cruise_on', False) or isinstance(ps, ConfigPanelState):
            return {}
        col = tuple(PANEL_PING_COLOR_CENTER if getattr(a, 'cruise_center', False) else PANEL_PING_COLOR)
        out = {}
        try:
            for slot, row in (ps.table() or {}).items():
                if isinstance(row, dict) and row.get('command') == 'cruise':
                    out[str(slot)] = col
        except Exception:
            return {}
        return out

    def _panel_draw_frame(self):
        """(0.1.36) 左右のパネルを、パネルの今の状態に合わせる。プロファイルに無いパネルは隠す。
        (0.1.37) 絵は PIL で描いて HUD に渡す (HUD の描画スレッドが GL のテクスチャに上げる)。変わったときだけ。"""
        if not PANEL_DRAW_ENABLED or self.hud is None or not getattr(self.hud, 'initialized', False):
            return
        if not hasattr(self, '_panel_sent'):
            self._panel_sent = {}
            self._panel_fonts = HudFonts()
        panels = (self.inputs.panels if self.inputs is not None else None) or {}
        if self.cfgmode.active:
            panels = self.cfgmode.panels()                  # 0.1.43: コンフィグ中はコンフィグのパネル
        cfg0 = self.assist.cfg if getattr(self, 'assist', None) is not None else {}
        dot_on = bool(cfg0.get('panel.stick_dot', PANEL_STICK_DOT))
        for side in ('left_game', 'right_game'):
            ps = panels.get(side)
            hide = ps is None or (side == 'right_game' and PANEL_HIDE_RIGHT_IN_POV and self.is_pov_mode)
            sx, sy = (getattr(self, '_panel_stick_xy', None) or {}).get(side, (0.0, 0.0))
            self.hud.panel_stick(side, sx, sy, dot_on and not hide)         # 0.1.61: 点 (◎) は毎フレーム
            if hide:
                if self._panel_sent.get(side) is not None:
                    self.hud.panel_request(side, None)
                    self._panel_sent[side] = None
                continue
            try:
                pos = self._panel_pos(side)
                c = self.assist.cfg if getattr(self, 'assist', None) is not None else {}   # 0.1.52: コンフィグでも変わるので assist.cfg から
                shape = panel_bg_shape(c)                                                   # 0.1.47
                alpha = float(c.get('panel.bg_alpha', PANEL_BG_ALPHA))
                tilt = float(c.get('panel.tilt_deg', PANEL_TILT_DEG))
                sel_shape = c.get('panel.select_shape', PANEL_SELECT_SHAPE)                 # 0.1.54
                sel_alpha = float(c.get('panel.select_alpha', PANEL_SELECT_ALPHA))          # 0.1.55
                width = float(c.get('panel.width_m', PANEL_OVERLAY_WIDTH_M))                # 0.1.61
                tscale = float(c.get('panel.text_scale', PANEL_TEXT_SCALE))
                smark = c.get('panel.select_mark', PANEL_SELECT_MARK)
                ascale = float(c.get('panel.arrow_scale', PANEL_ARROW_SCALE))
                iring = bool(c.get('panel.inner_ring', PANEL_INNER_RING))
                asp = max(1.0, min(2.0, float(c.get('panel.aspect', PANEL_ASPECT))))       # 0.1.61
                pings = self._panel_pings(ps)                                               # 0.1.61
                sig = (id(ps), tuple(ps.stack), ps.selected, pos, ps.root, shape, alpha, tilt, sel_shape, sel_alpha, width, tscale,
                       smark, ascale, iring, tuple(sorted(pings.items())), asp)
                if sig == self._panel_sent.get(side):
                    continue
                self.hud.panel_request(side, draw_panel_image(ps, self._panel_fonts, bg_shape=shape, bg_alpha=alpha, select_shape=sel_shape,
                                                        select_alpha=sel_alpha, text_scale=tscale, select_mark=smark,
                                                        arrow_scale=ascale, inner_ring=iring, pings=pings, aspect=asp), pos,
                                       width * asp, tilt, texel_aspect=asp)
                self._panel_sent[side] = sig
            except Exception as e:
                print("[Panel Warning] パネル {} を描けません: {}: {}".format(side, type(e).__name__, e))
                self._panel_sent[side] = 'error'

    def update(self, left_ctr, right_ctr):
        if self.vclink is not None:
            self.vclink.frame(time.time())         # 0.1.44 (0.1.57: スロットルの入力の中から移した。コンフィグ中も命令を読む)
        self._input_frame(left_ctr, right_ctr)     # 0.1.21: 生の入力は InputLayer へ (無ければ VirtualPad.update)

        if self.joystick_grabbed:
            q_curr = get_controller_quaternion(right_ctr)
            if self.grab_base_q is None:
                self.grab_base_q = q_curr
                self.grab_heading = self._controller_heading(right_ctr)

            pitch_output, roll_output, yaw_output = self._stick_outputs(q_curr)

            axisX = 1.0 - roll_output    # vJoy X = エルロン(ロール)
            axisY = pitch_output         # vJoy Y = エレベーター(ピッチ)
            axisZ = 1.0 - yaw_output     # vJoy Z = ラダー(ヨー)
        else:
            axisX = 0.5
            axisY = 0.5
            axisZ = 0.5

        hold_axes = self.cfgmode.active and CONFIG_HOLD_AXES           # 0.1.43: コンフィグ中は軸を入ったときの値のまま
        if hold_axes:
            pass
        elif self.config.joystick_updates_only_when_grabbed:
            self._hud_axes = self._update_grabbable_joystick(axisX, axisY, axisZ)
        else:
            self._hud_axes = self._update_joystick_normal(axisX, axisY, axisZ)

        self._update_pad_and_pov(left_ctr, right_ctr)
        self._panel_and_config_frame(left_ctr, right_ctr)            # 0.1.32 / 0.1.43: パネルとコンフィグモード
        self._panel_draw_frame()                                      # 0.1.36: パネルを描く (変わったときだけ)
        self._hud_window_frame()                                      # 0.1.60: 覗く窓の大きさ (変わったときだけ)

        if not hold_axes:
            thr_y, thr_z = self._left_throttle_inputs(left_ctr)
            self.throttle_z.update(thr_z)
            self.throttle_y.update(thr_y)
            self.throttle_x.update(left_ctr.yaw)

        drive = self._drive_frame(self.throttle_z.x)                   # 0.1.42: RZ (と B モードの SL0 / SL1) はクルーズとブレーキを入れて書く
        out_rx, out_ry = self._view_rxry(self.throttle_x.x, self.throttle_y.x)   # 0.1.47: VIEW の間は頭の向き。スロットルの RX / RY は切れる
        self.device.set_axis(HID_USAGE_RY, self._clamp_vjoy(out_ry * 0x8000))
        self.device.set_axis(HID_USAGE_RX, self._clamp_vjoy(out_rx * 0x8000))

        if self.bus is not None:
            self.bus.tick()            # INPUT_BUS_REFRESH_SEC ごとに今の値を全部書き直す

        self._log_row()

        # リミッターの制限値（80%）を超えている間だけ、スロットルバーを黄色(#CECE27)にする
        # (信号 'sig:throttle_over_limit'。HUD_BAR_YELLOW_WHEN に入っている)
        is_over_limit = THROTTLE_ACCELERATOR_LIMITTER and (self.throttle_z.x > THROTTLE_ACCEL_LIMIT_RATIO)

        if self.hud:
            ax, ay, az = self._hud_axes
            if self.inputs is not None and TRIGGER_HUD:
                trg_values, trg_active = self.inputs.trigger_hud_values()     # 0.1.26: トリガーの区間の段
            else:
                trg_values, trg_active = None, False
            hud_roll = (ax - 0.5) * 2.0
            pnl_values = self.inputs.panel_hud_values() if (self.inputs is not None and PANEL_HUD) else None   # 0.1.31
            hud_yaw = (az - 0.5) * 2.0
            if self.hud_swap_yaw_roll:
                hud_yaw, hud_roll = hud_roll, hud_yaw
            now = time.time()
            has_left = self.inputs is not None and 'left_game' in (self.inputs.panels or {})
            mnvr_on = self._hud_hold('mnvr_app_menu', HUD_BMARK_APP_MENU_FALLBACK and not has_left and self.left_app_menu_pressed,
                                     HUD_MNVR_HOLD_SEC, now)
            if self.inputs is not None:
                mnvr_on = self.inputs.hud_mark('mnvr', now) or mnvr_on
            brake_on = self._hud_hold('brake', self.assist.brake_out > 0.01,
                                      HUD_BRAKE_HOLD_SEC, now) or (self.inputs is not None and self.inputs.hud_mark('brake', now))
            ind_labels, ind_shown = self._hud_indicators_frame(now)          # 0.1.61: 自分で決める通知の段
            ind_sigs = dict(('sig:ind{}'.format(k + 1), k < len(ind_shown) and bool(ind_shown[k])) for k in range(int(HUD_IND_SLOTS)))
            self.hud.update_hud_state(
                throttle_val=drive['hud_throttle'],                        # 0.1.42: ゲームへ出す値 (クルーズ・疑似ブレーキの後)
                pitch_val=(ay - 0.5) * 2.0,
                roll_val=hud_roll,
                yaw_val=hud_yaw,
                bmark_pressed=self.left_app_menu_pressed,
                cece27_toggle=self.is_cece27_active,
                pov_mode=self.is_pov_mode,
                signals=dict({'sig:throttle_over_limit': is_over_limit,
                         'sig:stick_grab': self._joystick_grabbed,
                         'sig:throttle_grab': self.throttle_z.throttle_grabbed,
                         'sig:cruise': bool(self.assist.cruise_on),
                         'sig:mnvr': mnvr_on,
                         'sig:config': self.cfgmode.active,                       # 0.1.43
                         'sig:config_gesture': self.cfgmode.gesture.state == 'hold',
                         'sig:brake': brake_on,
                         'sig:dpad_debug': self.dpad_debug_hud,
                         'sig:trigger_zone': trg_active and self.hud_debug_rows,          # 0.1.46: デバッグ用の段は HUD_DEBUG_ROWS のときだけ
                         'sig:panel': pnl_values is not None and self.hud_debug_rows,
                         'sig:font_test': bool(HUD_FONT_TEST) and self.hud_debug_rows}, **ind_sigs),
                buttons=self._vbtn_state,
                values={'throttle': self.throttle_z.x,
                        'cruise_power': drive['hud_throttle'] if self.assist.cruise_on else self.throttle_z.x,
                        'cruise_center': self.assist.cruise_center,
                        'cfg': self.cfgmode.hud_text(now),
                        'dbg': self._dpad_debug_values(left_ctr, right_ctr) if self.dpad_debug_hud else None,
                        'trg': trg_values, 'pnl': pnl_values, 'ind': ind_labels}
            )