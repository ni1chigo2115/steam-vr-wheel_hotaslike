# -*- coding: utf-8 -*-
"""
VC コンソール (vc_gui.py): PC の画面に出す設定とログの窓。別プロセスで動く。

■ これは何か
  - 古い configurator.py (wxPython) を広げた窓。ログ・設定・プロファイル・パネルを 1 つの窓にまとめる。
  - ジョイスティック本体 (_joystick.py の 60 Hz のループ) とは別のプロセス。ここで止まっても本体には触れない。
  - Python 3.5 / wxPython 4.0.x で動く書き方だけを使う (f 文字列・型注釈・:= は使わない)。

■ 起動
  - リポジトリの直下で:  python -m steam_vr_wheel.vc_gui [--profile ファイル名] [--log ログのパス]
  - または:             python vc_gui.py [--profile ファイル名] [--log ログのパス]
  - _joystick.py が pythonw -m steam_vr_wheel.vc_gui で起動する (その部分は _joystick.py 側。[CONFIG] のフラグが True のとき)。
  - 二重起動はしない (wx.SingleInstanceChecker)。もう 1 つ動いていたら、何も言わずに終わる。
  - --profile: プロファイルのタブで最初に選ぶファイル (省略時は default.json)。ファイル名だけの引数も同じ意味 (古い書き方)。
  - --log: 読むログのパス (省略時は <このフォルダ>/media/vc_log.txt)。
  - --status / --cmd / --alive: コクピット本体 (_joystick.py) との受け渡しファイル (下の「コクピットとの受け渡し」)。省略時は <このフォルダ>/media/ の既定の名前。
  - 前の起動のまま開いている窓は、新しい本体にも使い回される。だから pid などを引数から覚えず、状態は毎回 status ファイルから読む。
  - ログは _joystick.py が 1 行ずつ (完全な行、UTF-8、改行は \n) 足す。ジョイスティックの起動時と、8 MB を超えたときに空にされる。

■ タブ (どのタブでも、窓の上にコクピットの状態の 1 行が出る)
  0. コクピット  動いているコクピットの操作 (プロファイルの切り替え・読み直し・コンソールの出し隠し・デバッグ命令)。
  1. ログ       media/vc_log.txt を 250 ms ごとに読み足して出す。絞り込み・一時停止・消す・フォルダを開く。
  2. 設定       古い configurator と同じ項目。steam_vr_wheel.PadConfig 経由で読み書きし、変えたらすぐ保存する。
  3. プロファイル  profiles/*.json の "profile" (id / name / note) と "settings" を型つきの部品で編集する。書かないキーは書かないまま (= コードの既定)。
  4. ボタン     "input" (base / unbind / bindings) の編集 (0.1.4)。左右の X Y A B・グリップ・スティック押し込み・トリガーの割り当ての表と、
                そのほかの割り当ての一覧 (input / command / args)。
  5. パネル     "panels" (left_game / right_game) の木と項目のフォームと丸い見本 (左右 2 つ並べる)。警告の一覧は変えるたびに作り直す。

■ 0.1.16 の足したもの (_joystick.py v0.1.61 の形に合わせた)
  - 起動時の設定 (_joystick.py の STARTUP_SETTINGS): HUD の見出しに 板の距離・MNVR / BRAKE の表示名・遠さ・部品の密度と大きさ など、
    新しい見出し「実験・デバッグ (次の起動から)」に exp.* (JOY_LEGACY_SCALING / HUD_OPACITY / HUD_RENDER_SCALE など)。
    どれもコクピットを次に起動したときから効く。文字の設定は 'text' の種類 (大文字にする)。
  - プロファイルのタブに「HUD の上下」(hud.position の EYE / LOW の上下 [m]) とリセット。その場でコクピットへ送る。
  - パネルの項目の HUD の印は MNVR / BRAKE と大文字で出す (コクピットはどちらでも受ける)。

■ 0.1.15 の足したもの (_joystick.py v0.1.61 の形に合わせた)
  - プロファイルのタブに「HUD の通知の段」(settings の hud.indicators): 右の列の CRUISE の下に出す項目 (GEAR / FLARE /
    AUTO PILOT など) を自分で並べる。名前・見張る vJoy のボタン・出し方 (pulse / toggle)・残す秒数。足す / 直す / 消す / 上へ / 下へ。
    変えたらコクピットへその場で送る (保存は保存ボタン)。
  - パネルの項目の「HUD の印 (hud)」で、mnvr / brake のほかに通知の段の名前も選べる。
  - ラベルの文字の検査で、改行 (文字の \n) を「HUD の文字で出せない字」と言わない。

■ 0.1.14 の足したもの (_joystick.py v0.1.61 の形に合わせた)
  - 設定: panel.width_m (パネルの幅) / panel.text_scale (パネルの文字の倍率)。
  - パネルの見本で、項目名の改行 (本当の改行か、文字の \n。3 行まで) をコクピットと同じように描く。
  - 設定: panel.select_mark (選んだ項目の印: 扇形 / 矢印 / 両方) / panel.arrow_scale (矢印の長さ) / panel.inner_ring (中心の円) / panel.stick_dot (スティックの位置の点) / panel.aspect (横長の割合)。
  - プロファイルのタブで、値が変わっていない行の変更は送らない (読み込みのときの wx のイベントが後から届くと、コクピットへ同じ値が
    何本も返って重くなっていた。#159)。

■ 0.1.13 の足したもの (_joystick.py v0.1.60 の形に合わせた)
  - 設定: hud.window_scale / hud.window_width_scale (覗く窓の大きさ。全体と横幅。コクピットではその場で変わる)。

■ 0.1.12 の足したもの (_joystick.py v0.1.55 の形に合わせた)
  - 即時反映 (ユーザー 2026-12-03): プロファイルのタブで値を変えると、そのプロファイルがコクピットの今のものなら、
    命令 {"cmd": "setting", ...} ですぐにコクピットへ送る (コクピットはその場で使うだけ。保存は今まで通り保存ボタン)。
    逆に、コクピットのコンフィグのメニューで変えた値 (users/profiles/<名前>.json) は、1 秒ごとに見て、変わったらその場で表に出す
    (「保存していない変更」の印が付く。保存するとプロファイルに入る)。
  - 設定: hud.mode (プロファイルごとの HUD MODE)、panel.stick_deadzone / panel.stick_release (選び始めと戻り)、
    config.exec / config.flick_return_sec (コンフィグの実行)、panel.select_alpha (選んだ扇形の濃さ)。

■ 0.1.11 の足したもの (_joystick.py v0.1.54 の形に合わせた)
  - 設定: panel.tilt_exec / panel.tilt_exec_min / panel.rearm_margin / panel.slide_exec (右パネルの倒し実行)、
    config.flick_min / config.flick_back (コンフィグの flick)、panel.select_shape (選んだ扇形の辺)。
  - コクピットのコンフィグのメニューで変えた値は、本体が users/profiles/<名前>.json に保存する (プロファイルの JSON とは別のファイル)。
    0.1.10 までの窓はそれを読まなかったので、コクピットで変えた値が窓に出なかった。0.1.11 からは、プロファイルを読むときに重ねて出す。
    窓で保存すると、重ねた値はプロファイルに入り、users/ の同じ値は消す (窓で直した値が、users/ の古い値に負けないように)。

■ 0.1.10 の足したもの (_joystick.py v0.1.52 の形に合わせた)
  - 設定: throttle.sensitivity (スロットルの感度)、cruise.travel_cut / cruise.travel_cut_center (クルーズ中の稼働距離を何 % 短くするか)、
    panel.bg_alpha (パネルの背景の濃さ)、panel.tilt_deg (傾き)、panel.side_offset_m / panel.below_gap_m (置き場所)。

■ 0.1.9 の足したもの (_joystick.py v0.1.51 の形に合わせた)
  - 設定: view.double (button / key / off)、view.double_button (vJoy ボタン)、view.double_key (キー)。
    VIEW のダブルクリックで押すもの。パネルの項目の「ダブルクリック」の欄 (double) を書いた項目は、そちらが優先。

■ 0.1.8 の足したもの (_joystick.py v0.1.50 の形に合わせた)
  - 設定: stick.max_angle_x/y/z (操縦桿の角度の範囲。この角度で出力が端)。

■ 0.1.7 の足したもの (_joystick.py v0.1.49 の形に合わせた)
  - パネルの項目の命令が view のとき「ダブルクリック」の欄 (既定: vJoy ボタン 10 / vJoy ボタン / キーボード / 使わない) と番号・キーの欄。
    項目の "double" に書く。命令を view 以外にすると double は消す。知らない形の double は書き換えない。
  - 設定: stick.ramp_min_x/y、stick.ramp_max_x/y (出力ランプ。ロールとピッチ)。

■ 0.1.6 の足したもの (_joystick.py v0.1.48 の形に合わせた)
  - 設定 cruise.double_click_sec を panel.double_click_sec に改名 (クルーズと VIEW のダブルクリックで使う)。
  - パネルの項目のキー double (VIEW のダブルクリックで押すもの) を、知らないキーとして警告しない。フォームの欄はまだ無い (JSON に書く)。

■ 0.1.5 の足したもの (_joystick.py v0.1.47 の形に合わせた)
  - プロファイルの欄 (選び・再読込・保存) を、どのタブでも窓の上に出す。選ぶと、動いているコクピットにも profile_load を送る
    (SWITCH_COCKPIT_ON_CHOOSE)。起動したときは、動いているコクピットのプロファイルを開く (--profile を書いたときはそちら)。
  - パネルの項目の命令に key (キーボードのキー。欄にキーの名前を書く) と view (押している間、頭の向きを RX / RY へ) を足した。
    割り当ての命令にも key と view を足した。
  - 設定: stick.deadzone_x/y/z (デッドゾーン)、throttle.accel_threshold (黄色の領域に入る押し込み)、throttle.rxry_output、view.*、
    panel.bg_shape (パネルの背景の形)。プロファイルのタブは見出しごとにまとめ、上の「移動」で見出しへ飛べる。
  - コクピットの中でプロファイルを替えたら、上の欄もそれに合わせる (保存していない変更があるときは替えずに知らせる)。

■ 0.1.4 の足したもの (_joystick.py v0.1.46 の形に合わせた)
  - 「ボタン」タブ: 表の 1 行 = 物理の入力 1 つ。選ぶと unbind (既定の割り当てを外す) と bindings (自分の割り当て) を書く。
    unbind は既定の割り当てだけを外し、プロファイルの bindings は外さない。だから「置き換え」= unbind + bindings、「出さない」= unbind だけ。
  - 設定: input.trigger_* と panel.glyph_side / panel.glyph_map。プロファイルのタブ: id / name / note の欄。
  - パネル: 左右ごとの latch。項目の glyph (印)。ラベルの「印…」ボタンで {A} {LB} などのトークンを入れる。見本にも印を出す。
  - 印の字体 media/hotas_sacc/gamepad_xboxone.otf を wx.Font.AddPrivateFont (wx 4.1 以上) で読む。読めなければ名前 ([A] など) で出す。

■ コクピットとの受け渡し (0.1.2。形は _joystick.py v0.1.44 と合わせてある)
  - 読む: media/vc_status.json  本体が約 1 秒ごと (と変わったとき) に書く。
      {"format":"vc-status","format_version":1,"pid","app_version","profile_file","profile_name","profiles":[...],"config_mode","console_hidden","time"}
      time が 5 秒より古い、またはファイルが無いときは「止まっている」とみなす (STATUS_STALE_SEC)。
  - 書く (足す): media/vc_cmd.txt  1 行に JSON 1 つ (UTF-8、\n 終わり)。毎回、追記モードで開く。
      {"cmd":"profile_load","file":"x.json"} / {"cmd":"profile_reload"} / {"cmd":"debug","name":"hud_recenter"} / {"cmd":"console","show":true} / {"cmd":"quit"}
  - 書く (上書き): media/vc_gui_alive.txt  1 秒ごとに str(time.time())。本体はこれが新しい間だけ黒いコンソールを隠す。
      閉じるときは消す (消せなければ 0 を書く)。wx.Timer (TICK_MS) で書く。
  - 保存したプロファイルが本体の今のプロファイルなら、自動で profile_reload を送る。
  - 窓を閉じるとき、コクピットが動いていれば「コクピットも終了する / この窓だけ閉じる / キャンセル」を聞く。

■ ファイルの受け渡し (契約)
  - 読む: <このファイルのフォルダ>/media/vc_log.txt   (UTF-8、_joystick.py が 1 行ずつ足す。ジョイスティックの起動時に空にされる)
  - 読む/書く: <このファイルのフォルダ>/profiles/*.json  (format = 'vc-profile'、format_version = 1)
      保存の前に <名前>.json.bak へ古い中身を写す。知らないキーはそのまま残す。
      キーの順は format, format_version, profile, settings, input, panels、項目は label, glyph, type, folder, command, args, exec, hold, block_a, latch, hud。
      保存した中身は、ジョイスティックがプロファイルを読み直したとき (N キーで切り替え、または再起動) に効く。
  - 読む/書く: media/config.json (PadConfig が管理。古い設定タブだけが触る)
  - ファイルまわりは全部 try/except。失敗しても落とさず、状態バーに 1 行出す。

■ 作りの方針
  - 部品 (読み込み・並べ替え・警告の判定・ログの追いかけ) は wx に頼らない関数とクラスにしてある (テストしやすい)。
  - 警告の文は _joystick.py の load_input_profile / _read_panel_side と同じ決まりで数える (項目の数 n、届かない番号など)。
    _joystick.py の決まりを変えたら、validate_panels() も合わせる。
"""
import collections
import io
import json
import os
import re
import sys
import time

import wx

VC_GUI_VERSION = '0.1.16'

PACKAGE_DIR = os.path.dirname(os.path.abspath(__file__))
LOG_PATH = os.path.join(PACKAGE_DIR, 'media', 'vc_log.txt')
PROFILE_DIR = os.path.join(PACKAGE_DIR, 'profiles')
STATUS_PATH = os.path.join(PACKAGE_DIR, 'media', 'vc_status.json')      # 本体が書く状態
CMD_PATH = os.path.join(PACKAGE_DIR, 'media', 'vc_cmd.txt')             # この窓が足す命令
ALIVE_PATH = os.path.join(PACKAGE_DIR, 'media', 'vc_gui_alive.txt')     # この窓が 1 秒ごとに書く生存の印
DEFAULT_PROFILE_FILE = 'default.json'
USERS_DIRS = [os.path.join(os.path.dirname(PACKAGE_DIR), 'users'),     # 0.1.11: _joystick.py の USERS_DIR と
              os.path.join(PACKAGE_DIR, 'media', 'users')]             #   USERS_DIR_FALLBACK と同じ (コンフィグのメニューで変えた値の置き場)
SWITCH_COCKPIT_ON_CHOOSE = True   # [CONFIG] 0.1.5: 上のプロファイル欄で選んだら、動いているコクピット (VR 内) もそのプロファイルに切り替える

LOG_POLL_MS = 250                       # [CONFIG] ログを読みに行く間隔 (ミリ秒)
LOG_MAX_LINES = 3000                    # [CONFIG] 窓に残す行の数
LOG_FIRST_READ_MAX_BYTES = 512 * 1024   # [CONFIG] 最初に開いたとき、ファイルの終わりからこれだけ読む
LOG_READ_CHUNK_BYTES = 1024 * 1024      # [CONFIG] 1 回の読み込みの上限
STATUS_STALE_SEC = 5.0                  # [CONFIG] status の time がこれより古ければ「止まっている」
TICK_MS = 1000                          # [CONFIG] 生存の印を書く・状態を読む間隔 (ミリ秒)
WINDOW_SIZE = (1200, 780)               # [CONFIG] 窓の大きさ
PREVIEW_SIZE = 240                      # [CONFIG] パネルの見本の大きさ (画素。左右 2 つ並べる)
LABEL_OK_CHARS = 'ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789 /.-+'   # [CONFIG] HUD の文字で出せるラベルの文字 (外れたら情報を出す)
NEW_ITEM_LABEL = 'NEW'                  # [CONFIG] スロットを足したときのラベル

PANEL_SLOT_MAX = 8                      # 1 つの階層に置けるスロットの数 (_joystick.py の PANEL_SLOTS)
PANEL_BACK_SLOT = '1'                   # 下の階層で「戻る」に予約されている番号
VIEW_DOUBLE_BUTTON_DEFAULT = 10   # 0.1.7: _joystick.py の VIEW_DOUBLE_BUTTON と同じ (項目に double が無いときに押すボタン)
_NO_DOUBLE = object()
_NO_VALUE = object()              # 0.1.11: settings にキーが無い印             # 0.1.7: 項目に double が書かれていない印
ITEM_KEY_ORDER = ['label', 'glyph', 'type', 'folder', 'command', 'args', 'exec', 'hold', 'block_a', 'latch', 'hud', 'double']   # 0.1.6: double (VIEW のダブルクリック)
TOP_KEY_ORDER = ['format', 'format_version', 'profile', 'settings', 'input', 'panels']
PANEL_COMMANDS = ['vjoy_button', 'brake', 'cruise', 'config', 'key', 'view']   # 0.1.1: 'config' = コンフィグモードへ。0.1.5: 'key' = キーボード、'view' = 頭の向きを RX / RY へ
# 0.1.5: 命令 'key' に書けるキーの名前 (_joystick.py の KEY_SCANCODES と同じ。'sc:0x1E' の形も書ける)
KEY_NAMES = ['ESC', '1', '2', '3', '4', '5', '6', '7', '8', '9', '0', 'MINUS', 'EQUALS', 'BACKSPACE', 'TAB',
             'Q', 'W', 'E', 'R', 'T', 'Y', 'U', 'I', 'O', 'P', 'LBRACKET', 'RBRACKET', 'ENTER', 'LCTRL',
             'A', 'S', 'D', 'F', 'G', 'H', 'J', 'K', 'L', 'SEMICOLON', 'APOSTROPHE', 'GRAVE', 'LSHIFT', 'BACKSLASH',
             'Z', 'X', 'C', 'V', 'B', 'N', 'M', 'COMMA', 'PERIOD', 'SLASH', 'RSHIFT', 'NUMPAD_MULTIPLY', 'LALT', 'SPACE',
             'CAPSLOCK', 'F1', 'F2', 'F3', 'F4', 'F5', 'F6', 'F7', 'F8', 'F9', 'F10', 'F11', 'F12',
             'NUMPAD7', 'NUMPAD8', 'NUMPAD9', 'NUMPAD_MINUS', 'NUMPAD4', 'NUMPAD5', 'NUMPAD6', 'NUMPAD_PLUS',
             'NUMPAD1', 'NUMPAD2', 'NUMPAD3', 'NUMPAD0', 'NUMPAD_PERIOD', 'NUMPAD_ENTER', 'RCTRL', 'NUMPAD_DIVIDE', 'RALT',
             'HOME', 'UP', 'PGUP', 'LEFT', 'RIGHT', 'END', 'DOWN', 'PGDN', 'INSERT', 'DELETE']


def is_key_name(name):
    """0.1.5: 命令 'key' に書けるキーの名前か。"""
    s = str(name).strip().upper()
    if s.startswith('SC:'):
        try:
            v = int(s[3:], 0)
        except ValueError:
            return False
        return 0 < v <= 0xFF or 0xE000 < v <= 0xE0FF
    return s in KEY_NAMES


def key_args_names(args):
    if isinstance(args.get('keys'), list):
        return [str(k) for k in args['keys']]
    if 'key' in args:
        return [str(args['key'])]
    return []
CRUISE_ACTIONS = ['toggle', 'on', 'off', 'center']
HUD_MARKS = ['MNVR', 'BRAKE']           # 0.1.16: 大文字で書く (コクピットは小文字でも受ける)
IND_KEY = 'hud.indicators'              # 0.1.15: 自分で決める通知の段 (_joystick.py の hud_indicator_defs)
IND_MODES = ['pulse', 'toggle']         # pulse = 押している間 + 秒数 / toggle = 押すたびに出す・消す
IND_MODE_TEXT = ['pulse (押している間 + 秒数)', 'toggle (押すたびに出す / 消す)']
IND_SLOTS = 4                           # _joystick.py の HUD_IND_SLOTS (これより多い分は HUD に出ない)
IND_SEC_DEFAULT = 2.0                   # _joystick.py の HUD_IND_SEC
_CHECK_HUD_MARKS = list(HUD_MARKS)      # validate_panels が今のプロファイルで作り直す (通知の段の名前を足す)


def indicator_list(data):
    """0.1.15: settings の hud.indicators (一覧でなければ空)。"""
    st = data.get('settings') if isinstance(data, dict) else None
    raw = st.get(IND_KEY) if isinstance(st, dict) else None
    return [d for d in raw if isinstance(d, dict)] if isinstance(raw, list) else []


def indicator_keys(data):
    """0.1.15: パネルの項目の hud に書ける通知の段の名前 (id があれば id、無ければ label。大文字)。"""
    out = []
    for d in indicator_list(data):
        k = str(d.get('id') or d.get('label') or '').strip().upper()
        if k and k not in out:
            out.append(k)
    return out


def hud_mark_options(data):
    """0.1.15: 項目の hud の選び (mnvr / brake + 通知の段の名前)。"""
    return list(HUD_MARKS) + indicator_keys(data)


def indicator_text(d):
    """0.1.15: 一覧の 1 行の説明。"""
    btns = d.get('buttons')
    if isinstance(btns, int):
        btns = [btns]
    btn = ', '.join(str(b) for b in btns) if isinstance(btns, list) and btns else '-'
    mode = d.get('mode', 'pulse')
    sec = '' if mode == 'toggle' else '{}s'.format(d.get('sec', IND_SEC_DEFAULT))
    return btn, mode, sec
VJOY_AXES = ['HID_USAGE_X', 'HID_USAGE_Y', 'HID_USAGE_Z', 'HID_USAGE_RX',
             'HID_USAGE_RY', 'HID_USAGE_RZ', 'HID_USAGE_SL0', 'HID_USAGE_SL1']

# ---- パッドの印 (glyph) ----
GLYPH_NAMES = ['A', 'B', 'X', 'Y', 'LB', 'RB', 'LT', 'RT', 'VIEW', 'MENU', 'XBOX', 'LS', 'RS']   # ラベルの {A} などと項目の glyph に書ける名前
GLYPH_CHARS = {'A': 'a', 'B': 'b', 'X': 'x', 'Y': 'y', 'LB': '[', 'RB': ']', 'LT': '{', 'RT': '}',
               'XBOX': 'g', 'MENU': 'm', 'VIEW': 'v', 'LS': '<', 'RS': '>'}                      # 名前 -> 字体の中の文字 (_joystick.py と同じ)
GLYPH_SIDES = ['left', 'right', 'off']
GLYPH_MAP_DEFAULT = collections.OrderedDict([
    ('1', 'A'), ('2', 'B'), ('3', 'X'), ('4', 'Y'), ('5', 'LB'), ('6', 'RB'), ('7', 'VIEW'), ('8', 'MENU'), ('9', 'LS'), ('10', 'RS')])
GLYPH_FONT_PATHS = [os.path.join(PACKAGE_DIR, 'media', 'hotas_sacc', 'gamepad_xboxone.otf'),
                    os.path.join(PACKAGE_DIR, 'media', 'gamepad_xboxone.otf')]   # [CONFIG] 印の字体 (上から探す)
GLYPH_TOKEN_RE = re.compile(r'\{(?:btn:)?([A-Za-z0-9_]+)\}')      # {A} と {btn:A}

# ---- ボタンの割り当て (input) ----
# _joystick.py の DEFAULT_INPUT_BINDINGS と TRIGGER_BUTTON_BINDINGS の写し。あちらを変えたら合わせる。
# (入力の名前, 命令, 引数)。画面に「今の出力」を出すためと、unbind が要るかを知るために使う。
DEFAULT_INPUT_BINDINGS = [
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
    ('left.pov_mode', 'vjoy_dpad', {'pov': 1, 'buttons': [19, 20, 21, 22]}),
    ('right.stick_dir', 'vjoy_dpad', {'pov': 1, 'buttons': [19, 20, 21, 22]}),
]
TRIGGER_BUTTON_BINDINGS = {
    'analog': [('left.trigger_full', 'vjoy_button', {'button': 1, 'press_needs': 'trigger_press_button'}),
               ('right.trigger_full', 'vjoy_button', {'button': 9, 'press_needs': 'trigger_press_button'})],
    'steamvr': [('left.trigger', 'vjoy_button', {'button': 1, 'press_needs': 'trigger_press_button'}),
                ('right.trigger', 'vjoy_button', {'button': 9, 'press_needs': 'trigger_press_button'})],
}
ZONE_DEFAULT_RANGE = {'left': (4, 8), 'right': (12, 16)}      # 区画ボタンの既定の番号 (スティック押し込みを 5 つに割る)
INPUT_PARTS = ['menu', 'grip', 'stick_click', 'trigger', 'a', 'trigger_touch', 'trigger_value',
               'trigger_half', 'trigger_full', 'stick_dir', 'pov_mode']       # 左右それぞれにある入力の名前 (bN は別に数える)
INPUT_ALIASES = {'left.x': 'left.a', 'left.y': 'left.menu', 'right.b': 'right.menu'}   # 別名 -> 中の名前
BIND_COMMANDS = ['vjoy_button', 'vjoy_zone_button', 'vjoy_axis', 'vjoy_dpad', 'panel_execute', 'key', 'view']   # 0.1.5: 'key'、'view'
INPUT_BASES = ['default', 'none']
BIND_TABLE_ROWS = [      # (入力の名前, 画面の名前)。表の 1 行 = 物理の入力 1 つ
    ('left.a', '左 X  (left.a)'), ('left.menu', '左 Y  (left.menu)'), ('left.grip', '左 グリップ  (left.grip)'),
    ('left.stick_click', '左 スティック押し込み  (left.stick_click)'),
    ('left.trigger_full', '左 トリガー 引き切り  (left.trigger_full)'), ('left.trigger_half', '左 トリガー 半押し  (left.trigger_half)'),
    ('left.trigger_touch', '左 トリガー 触れる  (left.trigger_touch)'), ('left.trigger_value', '左 トリガー 軸  (left.trigger_value)'),
    ('right.a', '右 A  (right.a)'), ('right.menu', '右 B  (right.menu)'), ('right.grip', '右 グリップ  (right.grip)'),
    ('right.stick_click', '右 スティック押し込み  (right.stick_click)'),
    ('right.trigger_full', '右 トリガー 引き切り  (right.trigger_full)'), ('right.trigger_half', '右 トリガー 半押し  (right.trigger_half)'),
    ('right.trigger_touch', '右 トリガー 触れる  (right.trigger_touch)'), ('right.trigger_value', '右 トリガー 軸  (right.trigger_value)'),
]
INPUT_KEY_ORDER = ['base', 'unbind', 'bindings']
BINDING_KEY_ORDER = ['input', 'command', 'args']
PROFILE_KEY_ORDER = ['id', 'name', 'note']

DEBUG_COMMANDS = [('hud_recenter', 'HUD を基準に合わせ直す'), ('version', 'バージョンを出す'),
                  ('drive_status', 'drive_status'), ('bus_status', 'bus_status')]   # 本体の debug 命令の名前

GRAY = (110, 110, 110)
RED = (190, 30, 30)
ORANGE = (170, 100, 0)
LOG_BG = (0, 0, 0)                      # [CONFIG] ログの背景 (黒)
LOG_FG = (224, 224, 224)                # [CONFIG] ログの文字
LOG_WARN = (255, 220, 60)               # [CONFIG] 警告の行 (黄)
LOG_ERR = (255, 120, 120)               # [CONFIG] エラーの行 (薄い赤)
BLUE = (30, 80, 170)
GREEN = (30, 130, 60)


# ==============================================================================
# コクピット本体との受け渡し (wx に頼らない)
# ==============================================================================
def read_cockpit_status(path, now=None):
    """vc_status.json を読む。動いていれば dict、止まっている (無い・読めない・5 秒より古い) なら None。"""
    try:
        with io.open(path, 'r', encoding='utf-8') as f:
            st = json.load(f)
        if not isinstance(st, dict) or st.get('format') != 'vc-status':
            return None
        t = float(st.get('time'))
    except Exception:
        return None
    if now is None:
        now = time.time()
    if now - t > STATUS_STALE_SEC:
        return None
    return st


def send_cockpit_cmd(path, obj):
    """命令を 1 行の JSON にして追記する。返り値 = (成功か, 1 行)。"""
    try:
        line = json.dumps(obj, ensure_ascii=False) + '\n'
        with open(path, 'ab') as f:         # 毎回、追記モードで開く
            f.write(line.encode('utf-8'))
        return True, '命令を送りました: {}'.format(line.strip())
    except Exception as e:
        return False, '命令を送れません: {}'.format(e)


def write_alive(path):
    """生存の印 (今の時刻) を上書きする。失敗しても落とさず、成功かどうかだけ返す。"""
    tmp = path + '.tmp'
    try:
        with open(tmp, 'w') as f:        # 途中まで書いた空のファイルを読まれないよう、別名に書いてから差し替える
            f.write(str(time.time()))
        os.replace(tmp, path)
        return True
    except Exception:
        try:
            if os.path.exists(tmp):
                os.remove(tmp)
        except Exception:
            pass
        return False


def clear_alive(path):
    """閉じるとき: 生存の印を消す。消せなければ 0 を書く。"""
    try:
        if os.path.exists(path):
            os.remove(path)
        return
    except Exception:
        pass
    try:
        with open(path, 'w') as f:
            f.write('0')
    except Exception:
        pass


def same_profile_file(path, profile_file):
    """path が profiles フォルダの profile_file (ファイル名) と同じファイルか。"""
    try:
        if not path or not profile_file:
            return False
        if os.path.basename(path).lower() != os.path.basename(str(profile_file)).lower():
            return False
        return os.path.normcase(os.path.abspath(os.path.dirname(path))) == os.path.normcase(os.path.abspath(PROFILE_DIR))
    except Exception:
        return False


# ==============================================================================
# 設定の部品の定義 (プロファイルの settings と、brake 項目の args の上書きで共有する)
# ==============================================================================
def _spec(key, title, kind, default, help_text, choices=None, lo=None, hi=None, step=None):
    return {'key': key, 'title': title, 'kind': kind, 'default': default, 'help': help_text,
            'choices': choices, 'lo': lo, 'hi': hi, 'step': step}


SETTING_SPECS = [
    _spec('throttle.mode', 'スロットルの方式', 'choice', 'A',
          'A = スロットルを vJoy の RZ に出す。B = ゲームパッド式 (アクセルが SL0、ブレーキが SL1)。', choices=['A', 'B']),
    _spec('throttle.b_center_neutral', 'B: 中央が中立', 'bool', True,
          'B モードで、レバーが 50% より上ならアクセル、下ならブレーキにする。'),
    _spec('brake.method', 'ブレーキの出し方', 'choice', 'pseudo',
          'pseudo = スロットル出力から引く (0 未満にならない)。axis = ブレーキ専用の軸に出す。button = ブレーキ中に vJoy のボタンを押す。',
          choices=['pseudo', 'axis', 'button']),
    _spec('brake.max', 'ブレーキの最大', 'float', 1.0, 'ブレーキの一番強い効き (0〜1)。', lo=0.0, hi=1.0, step=0.05),
    _spec('brake.curve', 'ブレーキの曲線', 'float', 1.0, '1 = 直線。1 より大きいと、引き始めはやわらかく効く (0.2〜5)。', lo=0.2, hi=5.0, step=0.1),
    _spec('brake.smooth_sec', 'ブレーキのなめらかさ', 'float', 0.08, 'トリガーに追いつくまでの時間 (秒)。0 = すぐ追いつく。', lo=0.0, hi=1.0, step=0.01),
    _spec('brake.start', 'ブレーキの効き始め', 'float', 0.10, 'ブレーキが効き始めるトリガーの値 (0〜0.9)。', lo=0.0, hi=0.9, step=0.01),
    _spec('brake.full', 'ブレーキの全開', 'float', 0.95, '全開のブレーキになるトリガーの値 (0.1〜1)。', lo=0.1, hi=1.0, step=0.01),
    _spec('brake.axis', 'ブレーキの軸', 'choice', 'HID_USAGE_SL1', 'method が axis のとき、ブレーキを出す vJoy の軸。', choices=VJOY_AXES),
    _spec('brake.button', 'ブレーキのボタン', 'int', 28, 'method が button のとき、押す vJoy のボタン番号 (1〜128)。', lo=1, hi=128, step=1),
    _spec('brake.button_on', 'ボタンを押す量', 'float', 0.5, 'ボタンを押すブレーキ量 (0〜1)。', lo=0.0, hi=1.0, step=0.05),
    _spec('panel.double_click_sec', 'パネル: 二度引きの間隔', 'float', 0.40,
          'トリガーを 2 回引く間隔がこの秒数以内なら、ダブルクリック。クルーズの入り切りと VIEW のボタン (0.1〜1.5)。旧 cruise.double_click_sec。',
          lo=0.1, hi=1.5, step=0.05),
    _spec('cruise.double_tilt_sec', 'クルーズ: 二度倒しの間隔', 'float', 0.60,
          'CRUISE の方向にスティックを 2 回倒す間隔がこの秒数以内なら、通常 / 中央クルーズの切り替え (0.1〜1.5)。', lo=0.1, hi=1.5, step=0.05),
    _spec('cruise.exit_on_move', 'クルーズ: 動かして終える', 'floatnull', None,
          'null = トリガーの二度引きだけでクルーズを終える。数値 = つかんだレバーがこれだけ動いても終える (0〜1)。', lo=0.0, hi=1.0, step=0.01),
    _spec('cruise.adjust', 'クルーズ: つかんだとき', 'choice', 'temporary',
          'temporary = つかんでいる間だけレバーの値 (離すと戻る)。set = 離したところを新しいクルーズの値にする。locked = 変わらない。',
          choices=['temporary', 'set', 'locked']),
    _spec('cruise.travel_cut', 'クルーズ: 稼働距離を短く (%)', 'float', 0.0,
          'クルーズ中にスロットルをつかんだとき、0〜100% に動かす手の距離を何 % 短くするか (0〜90)。50 = 半分の距離。'
          '感度は throttle.sensitivity ÷ (1 − 割合) になる。', lo=0.0, hi=90.0, step=5.0),
    _spec('cruise.travel_cut_center', 'C クルーズ: 稼働距離を短く (%)', 'float', 0.0,
          'C クルーズ (センター) のときの同じもの (0〜90)。', lo=0.0, hi=90.0, step=5.0),
    _spec('stick.anti_deadzone_x', 'アンチデッドゾーン: 左右 (ロール)', 'float', 0.0,
          '操縦桿の左右 (ロール)。0 から動き始めた瞬間に、出力をこの値から始める (ゲーム側のデッドゾーンを打ち消す。0.20 ≒ Steam の 6500)。',
          lo=0.0, hi=0.5, step=0.01),
    _spec('stick.anti_deadzone_y', 'アンチデッドゾーン: 前後 (ピッチ)', 'float', 0.0,
          '操縦桿の前後 (ピッチ)。0 から動き始めた瞬間に、出力をこの値から始める (0.20 ≒ Steam の 6500)。',
          lo=0.0, hi=0.5, step=0.01),
    _spec('stick.anti_deadzone_z', 'アンチデッドゾーン: ひねり (ヨー)', 'float', 0.0,
          '操縦桿のひねり (ヨー)。0 から動き始めた瞬間に、出力をこの値から始める (0.20 ≒ Steam の 6500)。',
          lo=0.0, hi=0.5, step=0.01),
    _spec('throttle.anti_deadzone', 'アンチデッドゾーン: スロットル', 'float', 0.0,
          'スロットル。0 から動き始めた瞬間に、出力をこの値から始める (0.20 ≒ Steam の 6500)。',
          lo=0.0, hi=0.5, step=0.01),
    _spec('stick.adz_buffer', 'アンチデッドゾーンの無視幅', 'float', 0.02,
          'これより小さい入力は 0 のまま (手のぶれでふらつかないように)。', lo=0.0, hi=0.2, step=0.005),
    _spec('stick.deadzone_x', 'デッドゾーン: 左右 (ロール)', 'float', 0.0,
          '中央からこの量までの倒しは 0 にする。その外は端まで引き伸ばす (アンチデッドゾーンとは逆。先にこちらをかける)。',
          lo=0.0, hi=0.5, step=0.01),
    _spec('stick.deadzone_y', 'デッドゾーン: 前後 (ピッチ)', 'float', 0.0,
          '中央からこの量までの倒しは 0 にする。その外は端まで引き伸ばす。', lo=0.0, hi=0.5, step=0.01),
    _spec('stick.deadzone_z', 'デッドゾーン: ひねり (ヨー)', 'float', 0.0,
          '中央からこの量までのひねりは 0 にする (ヨーがすぐ入ってしまうとき)。その外は端まで引き伸ばす。', lo=0.0, hi=0.5, step=0.01),
    _spec('stick.ramp_min_x', '出力ランプ: 最小 (ロール)', 'float', 0.0,
          'Steam の出力ランプの最小値と同じ考え方。中央からこの量までの倒しは 0 (ドリフト対策。記事のおすすめ 0.03〜0.08)。'
          'デッドゾーンのあと、アンチデッドゾーンの前にかける (0〜0.5)。', lo=0.0, hi=0.5, step=0.01),
    _spec('stick.ramp_min_y', '出力ランプ: 最小 (ピッチ)', 'float', 0.0,
          '中央からこの量までの倒しは 0 (0〜0.5)。', lo=0.0, hi=0.5, step=0.01),
    _spec('stick.ramp_max_x', '出力ランプ: 最大 (ロール)', 'float', 1.0,
          'Steam の出力ランプの最大値と同じ考え方。この量まで倒すと出力が端になる (倒す距離が短くなる。1 = 今まで通り、0.5〜1)。',
          lo=0.5, hi=1.0, step=0.01),
    _spec('stick.ramp_max_y', '出力ランプ: 最大 (ピッチ)', 'float', 1.0,
          'この量まで倒すと出力が端になる (1 = 今まで通り、0.5〜1)。', lo=0.5, hi=1.0, step=0.01),
    _spec('stick.max_angle_x', '角度の範囲: 左右 (ロール)', 'float', 60.0,
          '操縦桿をこの角度 [度] まで傾けると出力が端になる。小さいほど敏感 (Steam の Dead Zone Outer と同じ働き。10〜120)。',
          lo=10.0, hi=120.0, step=1.0),
    _spec('stick.max_angle_y', '角度の範囲: 前後 (ピッチ)', 'float', 60.0,
          'この角度 [度] まで傾けると出力が端になる。小さいほど敏感 (10〜120)。', lo=10.0, hi=120.0, step=1.0),
    _spec('stick.max_angle_z', '角度の範囲: ひねり (ヨー)', 'float', 60.0,
          'この角度 [度] までひねると出力が端になる。ヨーが敏感なら大きくする (10〜120)。', lo=10.0, hi=120.0, step=1.0),
    _spec('throttle.sensitivity', 'スロットル: 感度', 'float', 1.4,
          '手の前後の動き × この値でレバーが動く。大きいほど短い距離で 0〜100% (既定 1.4 ≒ 21 cm。0.3〜5)。', lo=0.3, hi=5.0, step=0.1),
    _spec('throttle.accel_threshold', 'スロットル: 黄色に入る押し込み', 'float', 0.018,
          '約 80% の所で止まったレバーを、この速さ以上で押し込むと黄色の領域 (100% まで) に入る。'
          '1 フレームの動き [m] × 感度。小さいほど入りやすい (0〜0.2)。', lo=0.0, hi=0.2, step=0.002),
    _spec('throttle.rxry_output', 'スロットルの RX / RY を出す', 'bool', True,
          'false = 左手のひねり (RX) と前後 (RY) を vJoy へ出さない (RX / RY は中央)。VIEW で視点に使うとき向け。'),
    _spec('view.ref', 'VIEW: 頭の向きの基準', 'choice', 'hud',
          'VIEW の項目を実行している間、頭の向きを RX / RY に出す。hud = HUD の中心を見た向きが 0。room = ルームの正面 (着座位置のリセットの向き) が 0。',
          choices=['hud', 'room']),
    _spec('view.range_yaw_deg', 'VIEW: 左右の角度', 'float', 90.0, '頭を左右にこの角度 [度] 向けたら RX が端。', lo=10.0, hi=180.0, step=5.0),
    _spec('view.range_pitch_deg', 'VIEW: 上下の角度', 'float', 60.0, '頭を上下にこの角度 [度] 向けたら RY が端。', lo=10.0, hi=90.0, step=5.0),
    _spec('view.deadzone_deg', 'VIEW: 中央の遊び', 'float', 3.0, 'この角度 [度] までの向きは中央 (0) にする。', lo=0.0, hi=30.0, step=0.5),
    _spec('view.invert_x', 'VIEW: 左右を逆に', 'bool', False, 'true = 右を向くと RX が小さくなる。'),
    _spec('view.invert_y', 'VIEW: 上下を逆に', 'bool', False, 'true = 上を向くと RY が小さくなる。'),
    _spec('view.double', 'VIEW: ダブルクリックで押すもの', 'choice', 'button',
          'VIEW の項目を二度引き (スティックの項目は二度倒し) したとき。button = 下の vJoy ボタン、key = 下のキー、off = 使わない。'
          '押している間は VIEW を止め、RX / RY は中央。項目に double を書いたときは、そちらが優先。', choices=['button', 'key', 'off']),
    _spec('view.double_button', 'VIEW: ダブルクリックのボタン', 'int', 10,
          'view.double が button のときの vJoy ボタン番号 (1〜128。10 = Xbox の右スティック押し込みの DirectInput 番号)。', lo=1, hi=128, step=1),
    _spec('view.double_key', 'VIEW: ダブルクリックのキー', 'choice', 'V',
          'view.double が key のときのキーボードのキー。', choices=sorted(KEY_NAMES)),
    _spec('dpad.buttons', '十字キーのボタン', 'intlist4_or_null', None,
          'null = 十字キーは POV だけ。[上, 下, 左, 右] のボタン番号 (1〜128) をカンマで 4 つ書くと、ボタンでも出す。空欄 = null。'),
    _spec('input.trigger_half', 'トリガー: 半押しの深さ', 'float', 0.25,
          'この深さ以上引くと「半押し」とみなす (0〜1)。実機で直す出発点。', lo=0.0, hi=1.0, step=0.01),
    _spec('input.trigger_full', 'トリガー: 引き切りの深さ', 'float', 0.90,
          'この深さ以上引くと「引き切り」とみなす (0〜1)。', lo=0.0, hi=1.0, step=0.01),
    _spec('input.trigger_release', 'トリガー: 戻した深さ', 'float', 0.10,
          'この深さ以下に戻すと「戻した」とみなす。ロックもここで外れる (0〜1)。', lo=0.0, hi=1.0, step=0.01),
    _spec('input.trigger_half_delay', 'トリガー: 半押しを出すまでの待ち (秒)', 'float', 0.15,
          '二段 (both / switch) で、半押しの区間に入ってからこの秒数とどまったら半押しを出す。短いと引き切るときに半押しが先に出やすい。lock では使わない。',
          lo=0.0, hi=1.0, step=0.01),
    _spec('input.trigger_haptic', 'トリガー: 半押しで震える', 'bool', True,
          '半押しが成り立ったとき、そのコントローラーを 1 回短く震わせる。'),
    _spec('input.trigger_mode', 'トリガー: 二段の方式', 'choice', 'lock',
          'lock = 先に成り立った操作だけ (戻すまで他は出ない)。both = 半押しと引き切りが両方出る (引き切っても半押しは残る)。'
          'switch = 引き切ると半押しを外す (戻すまで引き切りだけ)。', choices=['lock', 'both', 'switch']),
    _spec('input.trigger_button_from', 'トリガーのボタンの出し方', 'choice', 'analog',
          'analog = アナログの値の引き切り (trigger_full) でボタン 1 / 9 を押す。steamvr = SteamVR の「押した」イベント (古い出し方)。',
          choices=['analog', 'steamvr']),
    _spec('panel.bg_shape', 'パネル: 背景の形', 'choice', 'circle',
          'パネルの後ろの薄黒い背景。circle = 丸 (既定)、square = 四角、none = 出さない。', choices=['circle', 'square', 'none']),
    _spec('panel.bg_alpha', 'パネル: 背景の濃さ', 'float', 0.43,
          '0 = 透明、1 = 透けない (既定 0.43)。景色が明るくて読みにくいときは大きくする。', lo=0.0, hi=1.0, step=0.05),
    _spec('panel.tilt_deg', 'パネル: 傾き (度)', 'float', 0.0,
          'プラスで上の端が奥へ倒れる (斜面を見上げる形)。パネルの中心を軸に回す (-30〜80)。', lo=-30.0, hi=80.0, step=1.0),
    _spec('panel.side_offset_m', 'パネル: 左右の離れ (m)', 'float', 0.10,
          'HUD の中心から左右のパネルの中心までの横の距離 [m] (0〜0.5)。', lo=0.0, hi=0.5, step=0.005),
    _spec('panel.below_gap_m', 'パネル: HUD からの下がり (m)', 'float', 0.02,
          'HUD の窓の下の端とパネルの上の端の間 [m] (-0.3〜0.5。マイナスで HUD に重なる)。', lo=-0.3, hi=0.5, step=0.005),
    _spec('panel.width_m', 'パネル: 幅 (m)', 'float', 0.16,
          '左右のパネルの幅 [m] (0.05〜0.5)。テクスチャの大きさは変えずに、オーバーレイを大きくする。', lo=0.05, hi=0.5, step=0.01),
    _spec('panel.text_scale', 'パネル: 文字の大きさ', 'float', 1.0,
          '項目と階層の文字の倍率 (0.5〜2.0)。扇形に入らないときは自動で縮む。', lo=0.5, hi=2.0, step=0.05),
    _spec('hud.window_scale', 'HUD: 覗く窓の大きさ (全体)', 'float', 1.0,
          'FAR / FAKEFAR で HUD を切り取る覗く窓の大きさの倍率 (0.3〜1.5)。1.0 = 0.438 x 0.391 m (0.55 m 先)。'
          '板・部品の角度・倍率は変わらない。機種に合わせて小さくする用。', lo=0.3, hi=1.5, step=0.02),
    _spec('hud.window_width_scale', 'HUD: 覗く窓の横幅', 'float', 1.0,
          '覗く窓の横幅だけに掛ける倍率 (0.3〜2.0)。全体の倍率の上に掛ける。横に長く・短くできる。', lo=0.3, hi=2.0, step=0.02),
    _spec('hud.mode', 'HUD の見せ方 (HUD MODE)', 'choice', 'fakefar',
          'このプロファイルの HUD の見せ方。書かなければ、全体の設定 (users/vc_user.json) か既定の fakefar。', choices=['fakefar', 'far', 'plate']),
    _spec('panel.stick_deadzone', 'パネル: 選び始めの倒し量', 'float', 0.60,
          'スティックをこの倒し量 (0.2〜0.95) 以上倒すと、パネルの項目を選ぶ。', lo=0.2, hi=0.95, step=0.01),
    _spec('panel.stick_release', 'パネル: 戻したとみなす倒し量', 'float', 0.45,
          '一度倒したあと、この倒し量 (0.1〜0.9) より内側に戻すと「中央に戻した」とみなす。選び始めより小さく。', lo=0.1, hi=0.9, step=0.01),
    _spec('panel.select_alpha', 'パネル: 選んだ扇形の濃さ', 'float', 0.78,
          '選んだ扇形の塗りの濃さ。0 = 透明、1 = 透けない (既定 0.78)。', lo=0.0, hi=1.0, step=0.05),
    _spec('config.exec', 'コンフィグ: 実行の方式', 'choice', 'flick',
          'flick = 倒しきって素早く戻すと実行 (既定)。hold = 倒したまま少し待つと実行。どちらでも左トリガーの半押しで実行できる。',
          choices=['flick', 'hold']),
    _spec('config.flick_return_sec', 'コンフィグ: flick の戻しの時間 (秒)', 'float', 0.25,
          '倒しきってから、この秒数 (0.05〜1) 以内に戻すと実行する。', lo=0.05, hi=1.0, step=0.01),
    _spec('panel.select_shape', 'パネル: 選んだ扇形の辺', 'choice', 'straight',
          'straight = 外側と内側の辺を直線にする (既定)。arc = 円弧 (0.1.52 まで)。', choices=['straight', 'arc']),
    _spec('panel.select_mark', 'パネル: 選んだ項目の印', 'choice', 'both',
          'sector = 扇形の塗りだけ (0.1.60 まで)。arrow = 中心から項目へ向く矢印だけ。both = 両方 (既定)。', choices=['sector', 'arrow', 'both']),
    _spec('panel.inner_ring', 'パネル: 中心の円', 'bool', True,
          '中心の円の線を描く (既定 true)。'),
    _spec('panel.stick_dot', 'パネル: スティックの位置の点', 'bool', True,
          'パネルの中心に、スティックの位置を表す点 (◎) を出す (既定 true)。'),
    _spec('panel.aspect', 'パネル: 横長の割合', 'float', 1.15,
          '横 / 縦 (1.0〜2.0、既定 1.15)。項目の間隔と背景だけを横に広げる (文字と中心の円は伸ばさない)。幅は panel.width_m x この値。', lo=1.0, hi=2.0, step=0.05),
    _spec('panel.arrow_scale', 'パネル: 矢印の長さ', 'float', 1.0,
          '矢印の長さの倍率 (0.2〜2.0)。1.0 = 中心から項目の文字の手前まで。', lo=0.2, hi=2.0, step=0.05),
    _spec('panel.tilt_exec', 'パネル: 右の倒し実行の方式', 'choice', 'centre',
          'centre = 中央から倒した瞬間に実行 (今まで通り)。threshold = 倒し量が「実行の閾値」を越えた瞬間に実行し、'
          '「再装填の幅」だけ戻すと、また実行できる (中央まで戻さなくてよい)。', choices=['centre', 'threshold']),
    _spec('panel.tilt_exec_min', 'パネル: 実行の閾値', 'float', 0.80,
          'threshold のとき、この倒し量 (0.5〜0.98) を越えた瞬間に実行する。', lo=0.5, hi=0.98, step=0.01),
    _spec('panel.rearm_margin', 'パネル: 再装填の幅', 'float', 0.05,
          'threshold のとき、実行の閾値からこれだけ戻すと再装填する (0〜0.2)。小さすぎると閾値の付近の揺れで連発し、'
          '大きすぎると押し直すときに角度がずれて隣の項目を選びやすい。', lo=0.0, hi=0.2, step=0.01),
    _spec('panel.slide_exec', 'パネル: 滑り込みで実行', 'bool', False,
          'threshold のとき、閾値を越えたまま隣の項目へ滑り込んでも実行する。false = 一度戻してから越えた項目だけ実行する。'),
    _spec('config.flick_min', 'コンフィグ: flick の倒しきり', 'float', 0.80,
          'コンフィグのパネルで、この倒し量 (0.5〜1) まで倒すと「倒しきり」。', lo=0.5, hi=1.0, step=0.01),
    _spec('config.flick_back', 'コンフィグ: flick の戻し', 'float', 0.75,
          '倒しきった後、0.25 秒以内にこの倒し量より内側へ戻すと実行する (0.3〜0.95。倒しきりより小さく)。', lo=0.3, hi=0.95, step=0.01),
    _spec('panel.glyph_side', 'パネル: 印を出す側', 'choice', 'left',
          'パネルのラベルの横に、割り当てたボタンのパッドの印を自動で出す位置。off = 出さない。', choices=GLYPH_SIDES),
    _spec('panel.glyph_map', 'パネル: ボタン番号と印の対応', 'glyphmap', GLYPH_MAP_DEFAULT,
          '{"vJoy のボタン番号": "印の名前"} の形。印の名前は ' + ' '.join(GLYPH_NAMES) + ' のどれか。書くと既定の表の代わりになる。'),
    # 0.1.16: 起動時の設定 (_joystick.py の STARTUP_SETTINGS)。次の起動から効く
    _spec('hud.board_dist_m', 'HUD: 板の距離 [m] (次の起動から)', 'float', 0.55,
          '目から板 (HUD の部品を並べる面) までの距離 (0.3〜2.0)。部品の角度と、板・覗く窓の見える大きさは保つ (部品の文字は遠いほど小さく見える。'
          'HUD: 部品の大きさで合わせる)。', lo=0.3, hi=2.0, step=0.01),
    _spec('hud.mnvr_text', 'HUD: MNVR の表示名 (次の起動から)', 'text', 'MNVR',
          'MNVR の印の文字 (英大文字・数字・空白 / . - +)。ゲームに合わせて SNAP などに。'),
    _spec('hud.brake_text', 'HUD: BRAKE の表示名 (次の起動から)', 'text', 'BRAKE', 'BRAKE の印の文字。'),
    _spec('hud.mnvr_hold_sec', 'HUD: MNVR を残す秒数 (次の起動から)', 'float', 1.5, 'ボタンを離してから MNVR の印を残す秒数。', lo=0.0, hi=10.0, step=0.1),
    _spec('hud.brake_hold_sec', 'HUD: BRAKE を残す秒数 (次の起動から)', 'float', 0.3, 'ブレーキが 0 に戻ってから BRAKE の印を残す秒数。', lo=0.0, hi=10.0, step=0.1),
    _spec('hud.depth_distance_m', 'HUD: 遠さ [m] (次の起動から)', 'float', 20.0,
          'FAR / FAKEFAR で HUD を見せる遠さ (板の面から奥へ)。0 = 板に貼り付き。', lo=0.0, hi=200.0, step=1.0),
    _spec('hud.fakefar_dist_m', 'HUD: FAKEFAR の置き場所 [m] (次の起動から)', 'float', 0.56,
          'FAKEFAR のオーバーレイを板から何 m 奥に置くか。ほかのオーバーレイに隠れない範囲で大きいほど揺れが減る。', lo=0.0, hi=5.0, step=0.01),
    _spec('hud.far_window_clip', 'HUD: FAR で窓の形に切り抜く (次の起動から)', 'bool', True, 'true = SACC のようにガラスの形で切り抜く。'),
    _spec('hud.part_angle_scale', 'HUD: 部品の密度 (次の起動から)', 'float', 0.7,
          '配置表の角度に掛ける倍率。小さいほど部品が十字線の方へ寄る (大きさは変えない)。', lo=0.3, hi=1.5, step=0.01),
    _spec('hud.scale', 'HUD: 部品の大きさ (次の起動から)', 'float', 0.85, 'HUD の部品の大きさの倍率 (位置の角度は変えない)。', lo=0.4, hi=1.5, step=0.01),
    _spec('hud.row_bg_alpha', 'HUD: 通知の段の背景の濃さ (次の起動から)', 'float', 0.35, '文字の下の黒い薄板の濃さ (0 = 無し)。', lo=0.0, hi=1.0, step=0.05),
    _spec('hud.clock', 'HUD: 時計を出す (次の起動から)', 'bool', True, '左の時計の段。'),
    _spec('hud.clock_tenths', 'HUD: 時計に 0.1 秒の桁 (次の起動から)', 'bool', True, '動画と見比べる用。false にすると描き直しが減る。'),
    _spec('hud.version_show', 'HUD: 版の表記を出す (次の起動から)', 'bool', True, '右上の版の表記。'),
    _spec('hud.splash_sec', 'HUD: 起動時の表示の秒数 (次の起動から)', 'float', 5.0, '起動時に真ん中に出すシステム名の秒数 (0 = 出さない)。', lo=0.0, hi=30.0, step=0.5),
    _spec('hud.log', 'HUD: デバッグログを出す (次の起動から)', 'bool', True, 'HUD の左上のログ。'),
    _spec('hud.ind_sec', 'HUD: 通知の段を残す秒数 (次の起動から)', 'float', 2.0, '通知の段 (pulse) を、ボタンを離してから残す秒数の既定 (段ごとの秒数が優先)。', lo=0.0, hi=60.0, step=0.5),
    _spec('hud.bank_scale', 'HUD: バンク角の目盛り (次の起動から)', 'bool', True, 'クロスヘアの下の弧の目盛り (SACC と同じ。指す印は出さない)。'),
    _spec('hud.debug_crosshair', 'HUD: 基準の十字線 (次の起動から)', 'bool', True, 'FAKEFAR / FAR で基準の目の真正面に出す十字線 (U キーでも切り替え)。'),
    _spec('exp.cruise', 'クルーズを使う (CRUISE_MODE_ENABLED)', 'bool', True, 'false = パネルの CRUISE の項目を実行しても何もしない。'),
    _spec('exp.panel_press_sec', 'パネル: ボタンを押している時間 (PANEL_PRESS_SEC)', 'float', 0.10, 'パネルの項目でボタンを出すときの押す時間 [秒]。', lo=0.02, hi=1.0, step=0.01),
    _spec('exp.config_gesture_sec', 'コンフィグに入る長さ (CONFIG_GESTURE_SEC)', 'float', 1.5, '両スティックを上に保つ時間 [秒]。', lo=0.5, hi=5.0, step=0.1),
    _spec('exp.joy_legacy_scaling', '操縦桿: 旧い計算 (JOY_LEGACY_SCALING)', 'bool', False,
          'true = 角度 x sin(θ/2) の旧い計算に戻す (新旧の比較用。第三の入力の検討のために残す)。'),
    _spec('exp.joy_align_to_grab_heading', '操縦桿: つかんだ向きに軸をそろえる (JOY_ALIGN_TO_GRAB_HEADING)', 'bool', True,
          'true = つかんだ瞬間のコントローラーの向きに軸をそろえる (プレイエリアの向きに依存しない)。'),
    _spec('exp.hud_opacity', 'HUD: 不透明度 (HUD_OPACITY)', 'float', 0.85, '線・文字・記号の不透明度 (0.8〜1.0 が目安)。', lo=0.1, hi=1.0, step=0.05),
    _spec('exp.hud_softness', 'HUD: やわらかさ (HUD_SOFTNESS)', 'float', 0.15, '縮小したときのやわらかさ。0 = くっきり。', lo=0.0, hi=1.0, step=0.05),
    _spec('exp.hud_render_scale', 'HUD: 内部の絵の細かさ (HUD_RENDER_SCALE)', 'float', 1.5,
          '1.0 = 以前と同じ、2.0 = 縦横 2 倍 (なめらかだが描き直しが重くなる)。', lo=0.5, hi=3.0, step=0.1),
    _spec('exp.hud_glow_strength', 'HUD: にじむ光の濃さ (HUD_GLOW_STRENGTH)', 'float', 0.35, '文字と線のまわりの光。', lo=0.0, hi=1.0, step=0.05),
    _spec('exp.hud_font_test', 'HUD: フォント確認の段 (HUD_FONT_TEST)', 'bool', True,
          'デバッグの段にボタン記号の確認を足す (そろそろ要らない。false で段が減る)。'),
    _spec('exp.throttle_limiter', 'スロットル: リミッター (THROTTLE_ACCELERATOR_LIMITTER)', 'bool', True, 'スロットルを一度止める高さを使う。'),
    _spec('exp.throttle_limit_ratio', 'スロットル: リミッターの高さ (THROTTLE_ACCEL_LIMIT_RATIO)', 'float', 0.8, '止める高さの割合。', lo=0.1, hi=1.0, step=0.01),
    _spec('exp.panel_hide_right_in_pov', 'パネル: 十字キーモードで右パネルを隠す', 'bool', False, 'true = 十字キーモードの間、右パネルを隠す。'),
    _spec('debug.keys', 'コンソールのキー', 'bool', False,
          'コンソールのキー (ショートカット) を使う。false = キーを押しても何もしない (誤爆を防ぐ)。'),
]
SETTING_KEYS = [s['key'] for s in SETTING_SPECS]
# 0.1.5: プロファイルのタブの見出し (キーの頭の部分 → 見出し)。上から順に並べる。どれにも合わないキーは最後の「その他」へ
SETTING_GROUPS = [
    ('スロットル', ['throttle.']),
    ('操縦桿 (デッドゾーン・アンチデッドゾーン)', ['stick.']),
    ('ブレーキ', ['brake.']),
    ('クルーズ', ['cruise.']),
    ('VIEW (頭の向き → RX / RY)', ['view.']),
    ('トリガー', ['input.']),
    ('十字キーとパネル', ['dpad.', 'panel.', 'config.']),
    ('HUD', ['hud.']),
    ('デバッグ', ['debug.']),
    ('実験・デバッグ (次の起動から)', ['exp.']),     # 0.1.16
]


def setting_group_index(key):
    for i, (_, heads) in enumerate(SETTING_GROUPS):
        if any(key.startswith(h) for h in heads):
            return i
    return len(SETTING_GROUPS)


BRAKE_ARG_SPECS = [s for s in SETTING_SPECS if s['key'].startswith('brake.')]
KNOWN_BRAKE_ARGS = [s['key'][len('brake.'):] for s in BRAKE_ARG_SPECS]


# ==============================================================================
# wx に頼らない部品: プロファイルの読み書き・並べ替え
# ==============================================================================
def read_json_ordered(path):
    """JSON を OrderedDict で読む (キーの順を保つ)。失敗したら例外。"""
    with io.open(path, 'r', encoding='utf-8') as f:
        return json.load(f, object_pairs_hook=collections.OrderedDict)


def _slot_sort_key(slot):
    s = str(slot)
    if s.isdigit():
        return (0, int(s), s)
    return (1, 0, s)


def order_item(item):
    """項目 (dict) のキーを決まった順に並べる。知らないキーは後ろにそのまま。"""
    if not isinstance(item, dict):
        return item
    out = collections.OrderedDict()
    for k in ITEM_KEY_ORDER:
        if k in item:
            out[k] = item[k]
    for k in item:
        if k not in out:
            out[k] = item[k]
    return out


def _order_table(table):
    if not isinstance(table, dict):
        return table
    out = collections.OrderedDict()
    for slot in sorted(table.keys(), key=_slot_sort_key):
        out[slot] = order_item(table[slot])
    return out


def _order_side(side, is_left):
    if not isinstance(side, dict):
        return side
    out = collections.OrderedDict()
    if is_left:
        if 'root' in side:
            out['root'] = side['root']
        if 'folders' in side:
            folders = side['folders']
            if isinstance(folders, dict):
                nf = collections.OrderedDict()
                for fname in folders:
                    nf[fname] = _order_table(folders[fname])
                out['folders'] = nf
            else:
                out['folders'] = folders
    else:
        if 'items' in side:
            out['items'] = _order_table(side['items'])
    for k in side:
        if k not in out:
            out[k] = side[k]
    return out


def _order_keys(d, order):
    """dict のキーを order の順にし、知らないキーは後ろにそのまま。"""
    if not isinstance(d, dict):
        return d
    out = collections.OrderedDict()
    for k in order:
        if k in d:
            out[k] = d[k]
    for k in d:
        if k not in out:
            out[k] = d[k]
    return out


def _order_input(inp):
    """input の中を base, unbind, bindings の順に。bindings の行は input, command, args の順。"""
    if not isinstance(inp, dict):
        return inp
    out = _order_keys(inp, INPUT_KEY_ORDER)
    if isinstance(out.get('bindings'), list):
        out['bindings'] = [_order_keys(r, BINDING_KEY_ORDER) for r in out['bindings']]
    return out


def order_profile(data):
    """保存用に、プロファイル全体のキーを決まった順に並べた OrderedDict を返す。"""
    if not isinstance(data, dict):
        return data
    out = collections.OrderedDict()
    for k in TOP_KEY_ORDER:
        if k not in data:
            continue
        if k == 'panels' and isinstance(data[k], dict):
            p = data[k]
            np_ = collections.OrderedDict()
            if 'left_game' in p:
                np_['left_game'] = _order_side(p['left_game'], True)
            if 'right_game' in p:
                np_['right_game'] = _order_side(p['right_game'], False)
            for pk in p:
                if pk not in np_:
                    np_[pk] = p[pk]
            out[k] = np_
        elif k == 'input':
            out[k] = _order_input(data[k])
        elif k == 'profile':
            out[k] = _order_keys(data[k], PROFILE_KEY_ORDER)
        else:
            out[k] = data[k]
    for k in data:
        if k not in out:
            out[k] = data[k]
    return out


def write_profile_file(path, data):
    """data を整えて UTF-8 の JSON で書く。書く前に古いファイルを <path>.bak へ写す。
    返り値 = バックアップを作ったか。失敗したら例外。"""
    text = json.dumps(order_profile(data), ensure_ascii=False, indent=2) + '\n'
    made_bak = False
    if os.path.exists(path):
        with open(path, 'rb') as f:
            old = f.read()
        with open(path + '.bak', 'wb') as f:
            f.write(old)
        made_bak = True
    tmp = path + '.tmp'
    with io.open(tmp, 'w', encoding='utf-8', newline='\n') as f:
        f.write(text)
    os.replace(tmp, path)
    return made_bak


def list_profile_files():
    """PROFILE_DIR の *.json のファイル名を名前順で返す。"""
    try:
        return sorted(n for n in os.listdir(PROFILE_DIR) if n.lower().endswith('.json'))
    except Exception:
        return []


# ------------------------------------------------------------------------------
# パッドの印 (glyph): ラベルの {A} などと自動の印 (wx に頼らない)
# ------------------------------------------------------------------------------
def split_label_tokens(text):
    """ラベルを [(種類, 値)] に分ける。種類 = 't' (ふつうの字) / 'g' (知っている印。値 = 名前) / 'u' (知らない印。値 = 書いたまま)。
    {A} も {btn:A} も印。知らない名前の {FOO} は字として描かれる ('u')。"""
    text = str(text)
    out = []
    pos = 0
    for m in GLYPH_TOKEN_RE.finditer(text):
        if m.start() > pos:
            out.append(('t', text[pos:m.start()]))
        if m.group(1) in GLYPH_NAMES:
            out.append(('g', m.group(1)))
        else:
            out.append(('u', m.group(0)))
        pos = m.end()
    if pos < len(text):
        out.append(('t', text[pos:]))
    return out


def label_plain_chars(text):
    """HUD の文字の検査に回す字 (知っている印は取り除く)。"""
    text = str(text).replace('\\n', '').replace('\\N', '').replace('\n', '')   # 0.1.15: 改行 (本当の改行か文字の \n) は検査しない
    return ''.join(v for k, v in split_label_tokens(text) if k != 'g')


def glyph_settings(data):
    """(panel.glyph_side, panel.glyph_map)。書いてなければ既定。"""
    st = data.get('settings') if isinstance(data, dict) else None
    st = st if isinstance(st, dict) else {}
    side = st.get('panel.glyph_side', 'left')
    if side not in GLYPH_SIDES:
        side = 'left'
    gmap = st.get('panel.glyph_map')
    try:
        check_glyph_map(gmap)
    except Exception:
        gmap = GLYPH_MAP_DEFAULT
    return side, gmap


def auto_glyph_name(row, gmap):
    """項目に自動で付く印の名前。無ければ None。glyph が false なら None、名前なら強制、無ければ vjoy_button の番号から引く。"""
    g = row.get('glyph')
    if g is False:
        return None
    if isinstance(g, str) and g in GLYPH_NAMES:
        return g
    if row.get('command') != 'vjoy_button':
        return None
    args = row.get('args') if isinstance(row.get('args'), dict) else {}
    num = args.get('button')
    if num is None and isinstance(args.get('buttons'), list) and args['buttons']:
        num = args['buttons'][0]
    if not _is_int(num):
        return None
    name = gmap.get(str(num))
    return name if name in GLYPH_NAMES else None


def label_parts(label, row, side, gmap):
    """見本に描く [(種類, 値)] を作る。ラベルに印のトークンがあれば自動の印は付けない。"""
    parts = split_label_tokens(label)
    if side == 'off' or any(k == 'g' for k, _ in parts):
        return parts
    name = auto_glyph_name(row, gmap)
    if name is None:
        return parts
    if side == 'right':
        return parts + [('t', ' '), ('g', name)]
    return [('g', name), ('t', ' ')] + parts


def trim_parts(parts, maxlen):
    """見本の字数に収める (印は 2 字ぶん)。収まらなければ最後を '..' にする。字だけなら昔の見本と同じ切り方。"""
    total = sum(2 if k == 'g' else len(v) for k, v in parts)
    if total <= maxlen:
        return parts
    lens, cur = [], 0                                   # 0.1.14: 改行があれば、いちばん長い行で比べる
    for k, v in parts:
        if k == 'g':
            cur += 2
            continue
        segs = v.replace('\\n', '\n').replace('\\N', '\n').split('\n')
        for j, seg in enumerate(segs):
            if j > 0:
                lens.append(cur)
                cur = 0
            cur += len(seg)
    lens.append(cur)
    if len(lens) > 1 and max(lens) <= maxlen:
        return parts
    out = []
    left = maxlen - 1
    for k, v in parts:
        w = 2 if k == 'g' else len(v)
        if w <= left:
            out.append((k, v))
            left -= w
        else:
            if k != 'g' and left > 0:
                out.append((k, v[:left]))
            break
    out.append(('t', '..'))
    return out


def check_glyph_map(v):
    """panel.glyph_map の値が正しいか。正しくなければ ValueError。"""
    if not isinstance(v, dict):
        raise ValueError(v)
    for k, g in v.items():
        if not (isinstance(k, str) and k.isdigit() and 1 <= int(k) <= 128):
            raise ValueError('番号は 1〜128: {!r}'.format(k))
        if not isinstance(g, str) or g not in GLYPH_NAMES:
            raise ValueError('印の名前: {!r}'.format(g))


def parse_glyph_map(text):
    """JSON の文字から panel.glyph_map を読む。形が違えば ValueError。"""
    v = json.loads(str(text), object_pairs_hook=collections.OrderedDict)
    check_glyph_map(v)
    return v


def _font_family_name(path):
    """otf / ttf の name 表から字体の名前 (family) を読む。読めなければ None。"""
    import struct
    with open(path, 'rb') as f:
        b = f.read()
    n = struct.unpack('>H', b[4:6])[0]
    for i in range(n):
        tag, _cs, off, _ln = struct.unpack('>4sIII', b[12 + 16 * i:28 + 16 * i])
        if tag != b'name':
            continue
        cnt, so = struct.unpack('>HH', b[off + 2:off + 6])
        best = None
        for j in range(cnt):
            p, _e, _l, nid, ln2, o = struct.unpack('>HHHHHH', b[off + 6 + 12 * j:off + 18 + 12 * j])
            if nid != 1:
                continue
            raw = b[off + so + o:off + so + o + ln2]
            text = raw.decode('utf-16-be') if p in (0, 3) else raw.decode('latin-1')
            if p == 3 or best is None:
                best = text
        return best
    return None


# ------------------------------------------------------------------------------
# ボタンの割り当て (input) を読み書きする道具 (wx に頼らない)
# ------------------------------------------------------------------------------
def normalize_input_name(name):
    """別名 (left.x など) を中の名前にする。"""
    name = str(name).strip()
    return INPUT_ALIASES.get(name, name)


def known_input_names():
    """左右の入力の名前 (別名は含めない)。"""
    return ['{}.{}'.format(h, p) for h in ('left', 'right') for p in INPUT_PARTS]


def is_known_input(name):
    n = normalize_input_name(name)
    return n in known_input_names() or re.match(r'^(left|right)\.b\d+$', n) is not None


def _button_from(data):
    st = data.get('settings') if isinstance(data, dict) else None
    v = st.get('input.trigger_button_from', 'analog') if isinstance(st, dict) else 'analog'
    return 'steamvr' if v == 'steamvr' else 'analog'


def _input_base(data):
    inp = data.get('input') if isinstance(data, dict) else None
    return 'none' if isinstance(inp, dict) and inp.get('base') == 'none' else 'default'


def default_binding_map(base, button_from):
    """既定の割り当て {入力の名前: (命令, 引数)}。base が none なら空。"""
    out = collections.OrderedDict()
    if base == 'none':
        return out
    rows = list(TRIGGER_BUTTON_BINDINGS.get(button_from, TRIGGER_BUTTON_BINDINGS['analog'])) + list(DEFAULT_INPUT_BINDINGS)
    for name, cmd, args in rows:
        out[name] = (cmd, args)
    return out


def managed_input_name(key, button_from):
    """表の入力が実際に指す名前。steamvr 方式のときの「引き切り」は <手>.trigger。"""
    if button_from == 'steamvr' and key.endswith('.trigger_full'):
        return key[:-len('_full')]
    return key


def managed_names(data):
    bf = _button_from(data)
    return set(managed_input_name(k, bf) for k, _ in BIND_TABLE_ROWS)


def _list_of(d, key):
    v = d.get(key) if isinstance(d, dict) else None
    return v if isinstance(v, list) else []


def describe_binding(cmd, args):
    """割り当て 1 つを短い文にする。"""
    args = args if isinstance(args, dict) else {}
    if cmd == 'vjoy_button':
        if _is_int(args.get('button')):
            return 'ボタン {}'.format(args['button'])
        if isinstance(args.get('buttons'), list):
            return 'ボタン {}'.format('+'.join(str(b) for b in args['buttons']))
    elif cmd == 'vjoy_axis' and isinstance(args.get('axis'), str):
        return '軸 {}'.format(args['axis'].replace('HID_USAGE_', ''))
    elif cmd == 'panel_execute':
        return 'パネル実行 {}'.format(args.get('panel'))
    elif cmd == 'vjoy_dpad':
        return '十字キー'
    elif cmd == 'key' and key_args_names(args):
        return 'キー {}'.format('+'.join(key_args_names(args)))
    elif cmd == 'view':
        return 'VIEW (頭の向き → RX/RY)'
    elif cmd == 'vjoy_zone_button':
        b = args.get('buttons')
        if isinstance(b, list) and len(b) == 5:
            return '区画ボタン {}'.format(','.join(str(x) for x in b))
        lo, hi = ZONE_DEFAULT_RANGE.get(args.get('hand'), (0, 0))
        return '区画ボタン {}〜{}'.format(lo, hi)
    return '{} {}'.format(cmd, json.dumps(args, ensure_ascii=False))


def read_binding_state(data, key):
    """表の 1 行ぶんの今の状態。返り値 dict: name / mode / button / axis / panel / buttons / changed / text。
    mode = default / none / button / axis / panel / zone / custom (複数や特殊で、表では 1 つに決められない)。"""
    bf = _button_from(data)
    name = managed_input_name(key, bf)
    default = default_binding_map(_input_base(data), bf).get(name)
    inp = data.get('input') if isinstance(data.get('input'), dict) else {}
    unbind = [normalize_input_name(n) for n in _list_of(inp, 'unbind')]
    rows = [r for r in _list_of(inp, 'bindings') if isinstance(r, dict) and normalize_input_name(r.get('input', '')) == name]
    st = {'name': name, 'mode': 'default', 'button': None, 'axis': None, 'panel': None, 'buttons': None,
          'changed': False, 'text': ''}
    if rows:
        st['changed'] = True
        text = ' + '.join(describe_binding(r.get('command'), r.get('args')) for r in rows)
        keeps_default = default is not None and name not in unbind
        if keeps_default:
            text += ' (+ 既定の {})'.format(describe_binding(default[0], default[1]))
        st['text'] = text
        st['mode'] = 'custom'
        if len(rows) == 1 and not keeps_default:
            cmd = rows[0].get('command')
            args = rows[0].get('args') if isinstance(rows[0].get('args'), dict) else {}
            if cmd == 'vjoy_button' and set(args) == set(['button']) and _is_int(args['button']):
                st['mode'], st['button'] = 'button', args['button']
            elif cmd == 'vjoy_axis' and set(args) == set(['axis']) and args['axis'] in VJOY_AXES:
                st['mode'], st['axis'] = 'axis', args['axis']
            elif cmd == 'panel_execute' and set(args) == set(['panel']) and args['panel'] in ('left_game', 'right_game'):
                st['mode'], st['panel'] = 'panel', args['panel']
            elif (cmd == 'vjoy_zone_button' and set(args) <= set(['hand', 'buttons']) and isinstance(args.get('buttons'), list)
                  and len(args['buttons']) == 5 and all(_is_int(x) for x in args['buttons'])):
                st['mode'], st['buttons'] = 'zone', list(args['buttons'])
    elif name in unbind:
        st['changed'] = True
        st['mode'] = 'none'
        st['text'] = 'なし'
    elif default is not None:
        st['text'] = '{} (既定)'.format(describe_binding(default[0], default[1]))
    else:
        st['text'] = 'なし'
        if _input_base(data) == 'none':
            st['text'] = 'なし (base が none)'
    return st


def apply_binding_choice(data, key, choice):
    """表の入力 1 つの割り当てを書き換える。choice = {'mode': default/none/button/axis/panel/zone, 'button', 'axis', 'panel', 'buttons'}。
    この入力の unbind と bindings の行だけを入れ替え、ほかの行・ほかの unbind は触らない。形が悪ければ ValueError。"""
    bf = _button_from(data)
    name = managed_input_name(key, bf)
    mode = choice.get('mode', 'default')
    if mode == 'zone' and not choice.get('buttons'):
        mode = 'default'                  # 番号を決めない区画ボタン = 既定
    inp = data.get('input')
    if not isinstance(inp, dict):
        if inp is not None:
            raise ValueError('input が { } の形ではありません')
        if mode == 'default':
            return
        inp = collections.OrderedDict()
        inp['base'] = 'default'
        data['input'] = inp
    if inp.get('unbind') is not None and not isinstance(inp.get('unbind'), list):
        raise ValueError('input.unbind が [ ] の形ではありません')
    if inp.get('bindings') is not None and not isinstance(inp.get('bindings'), list):
        raise ValueError('input.bindings が [ ] の形ではありません')
    unbind = [n for n in _list_of(inp, 'unbind') if normalize_input_name(n) != name]
    rows = [r for r in _list_of(inp, 'bindings')
            if not (isinstance(r, dict) and normalize_input_name(r.get('input', '')) == name)]
    if mode != 'default' and name in default_binding_map('default', bf):
        unbind.append(name)                # 既定の割り当てがある入力だけ unbind が要る
    args = collections.OrderedDict()
    cmd = None
    if mode == 'button':
        cmd = 'vjoy_button'
        args['button'] = int(choice['button'])
        rest = name.split('.', 1)[-1]          # トリガーは既定と同じ条件 (ロック・触れてから) を付ける (_joystick.py の既定の割り当てと同じ)
        if rest in ('trigger_full', 'trigger'):
            args['press_needs'] = 'trigger_press_button'
        elif rest == 'trigger_touch':
            args['press_needs'] = 'trigger_pre_press_button'
    elif mode == 'axis':
        cmd = 'vjoy_axis'
        args['axis'] = choice['axis']
    elif mode == 'panel':
        cmd = 'panel_execute'
        args['panel'] = choice['panel']
    elif mode == 'zone':
        cmd = 'vjoy_zone_button'
        args['hand'] = name.split('.')[0]
        args['buttons'] = [int(x) for x in choice['buttons']]
    if cmd is not None:
        row = collections.OrderedDict()
        row['input'] = name
        row['command'] = cmd
        row['args'] = args
        rows.append(row)
    if unbind:
        inp['unbind'] = unbind
    else:
        inp.pop('unbind', None)
    if rows:
        inp['bindings'] = rows
    else:
        inp.pop('bindings', None)


def set_input_base(data, base):
    """input.base を書く。input が無くて default にするなら何も書かない。"""
    inp = data.get('input')
    if not isinstance(inp, dict):
        if inp is not None:
            raise ValueError('input が { } の形ではありません')
        if base == 'default':
            return
        inp = collections.OrderedDict()
        data['input'] = inp
    inp['base'] = base


def other_binding_rows(data):
    """表で扱わない bindings の行 [(bindings の中の番号, 行)]。"""
    inp = data.get('input')
    managed = managed_names(data)
    out = []
    for i, r in enumerate(_list_of(inp, 'bindings')):
        if isinstance(r, dict) and normalize_input_name(r.get('input', '')) in managed:
            continue
        out.append((i, r))
    return out


def store_other_binding(data, index, row):
    """index の行を row にする。index が None なら足す。"""
    inp = data.get('input')
    if not isinstance(inp, dict):
        if inp is not None:
            raise ValueError('input が { } の形ではありません')
        inp = collections.OrderedDict()
        inp['base'] = 'default'
        data['input'] = inp
    rows = inp.get('bindings')
    if rows is None:
        rows = []
        inp['bindings'] = rows
    if not isinstance(rows, list):
        raise ValueError('input.bindings が [ ] の形ではありません')
    if index is None:
        rows.append(row)
    else:
        rows[index] = row


def delete_other_binding(data, index):
    inp = data.get('input')
    rows = _list_of(inp, 'bindings')
    if 0 <= index < len(rows):
        del rows[index]
        if not rows:
            inp.pop('bindings', None)


def validate_binding_row(input_name, command, args_text):
    """割り当ての行を調べる。返り値 = (止める問題, 警告, args の dict か None)。知らない入力名は警告、知らない命令と壊れた JSON は止める。"""
    errors, warnings, args = [], [], None
    name = str(input_name).strip()
    if not name:
        errors.append('入力の名前が空です')
    elif not is_known_input(name):
        warnings.append("知らない入力名です: '{}' (left.a / right.grip のような名前、または left.b12 のような生のボタン番号)".format(name))
    if command not in BIND_COMMANDS:
        errors.append("知らない命令です: {!r} ({} のどれか)".format(command, ', '.join(BIND_COMMANDS)))
    t = str(args_text).strip()
    if not t:
        args = collections.OrderedDict()
    else:
        try:
            args = json.loads(t, object_pairs_hook=collections.OrderedDict)
        except ValueError as e:
            errors.append('args が JSON ではありません: {}'.format(e))
            args = None
        else:
            if not isinstance(args, dict):
                errors.append('args は { } の形で書いてください')
                args = None
    if args is not None and not errors:
        if command == 'vjoy_button' and not (_is_int(args.get('button')) and 1 <= args['button'] <= 128) \
                and not isinstance(args.get('buttons'), list):
            warnings.append('vjoy_button には button (1〜128) が要ります')
        if command == 'vjoy_axis' and args.get('axis') not in VJOY_AXES:
            warnings.append('vjoy_axis の axis は {} のどれかです'.format(', '.join(VJOY_AXES)))
        if command == 'panel_execute' and args.get('panel') not in ('left_game', 'right_game'):
            warnings.append("panel_execute の panel は 'left_game' か 'right_game' です")
        if command == 'key':
            names = key_args_names(args)
            if not names:
                warnings.append('key には key (例 "1") か keys (例 ["LSHIFT", "1"]) が要ります')
            for k in names:
                if not is_key_name(k):
                    warnings.append('知らないキーの名前です: {!r}'.format(k))
    return errors, warnings, args


def _mtime(path):
    """0.1.12: ファイルの更新時刻。無い・読めないときは None。"""
    try:
        return os.path.getmtime(path) if path else None
    except Exception:
        return None


def cockpit_override_path(profile_path):
    """0.1.11: コクピットのコンフィグのメニューで変えた値のファイル (users/profiles/<名前>.json)。無ければ None。"""
    if not profile_path:
        return None
    for d in USERS_DIRS:
        p = os.path.join(d, 'profiles', os.path.basename(profile_path))
        if os.path.exists(p):
            return p
    return None


def read_cockpit_overrides(profile_path):
    """0.1.11: (ファイル, settings の dict) を返す。無い・読めないときは (None, {})。"""
    p = cockpit_override_path(profile_path)
    if p is None:
        return None, {}
    try:
        with io.open(p, 'r', encoding='utf-8') as f:
            data = json.load(f)
        st = data.get('settings') if isinstance(data, dict) else None
        if isinstance(st, dict):
            return p, st
    except Exception:
        pass
    return None, {}


def drop_cockpit_overrides(path, values):
    """0.1.11: users/ のファイルから、values (キー → 窓が重ねたときの値) と同じ値のキーを消す。
    窓で読んだ後にコクピットで変えた値は残す。返り値 = 消したキーの数。形は _joystick.py の _write_user_json と同じ。"""
    try:
        with io.open(path, 'r', encoding='utf-8') as f:
            data = json.load(f)
        st = data.get('settings') if isinstance(data, dict) else None
        if not isinstance(st, dict):
            return 0
        gone = [k for k, v in values.items() if k in st and st[k] == v]
        if not gone:
            return 0
        for k in gone:
            st.pop(k)
        tmp = path + '.tmp'
        with io.open(tmp, 'w', encoding='utf-8') as f:
            f.write(json.dumps({'format': 'vc-user-settings', 'format_version': 1, 'settings': st},
                               ensure_ascii=False, indent=2, sort_keys=True))
        os.remove(path)
        os.rename(tmp, path)
        return len(gone)
    except Exception:
        return 0


class ProfileModel(object):
    """今開いているプロファイル (data) とファイルの場所 (path)。2 つのタブ (プロファイル・パネル) が共有する。"""

    def __init__(self):
        self.path = None
        self.data = collections.OrderedDict()
        self.dirty = False
        self.override_path = None     # 0.1.11: 重ねた users/ のファイル
        self.overrides = {}           # 0.1.11: 重ねた値 (キー → 値)
        self.override_mtime = None    # 0.1.12: users/ のファイルの更新時刻 (変わったら読み直す)
        self.override_seen = {}       # 0.1.12: 前に見た users/ の中身 (コクピットが新しく変えた値だけを拾う)

    def load(self, path):
        """読む。返り値 = (成功か, 状態バーに出す 1 行)。失敗したら今の中身は変えない。"""
        try:
            data = read_json_ordered(path)
        except Exception as e:
            return False, '読めません: {}: {}'.format(os.path.basename(path), e)
        if not isinstance(data, collections.OrderedDict):
            return False, '読めません: {} の外側が {{ }} の形ではありません'.format(os.path.basename(path))
        self.path = path
        self.data = data
        self.dirty = False
        note = ''
        if data.get('format') != 'vc-profile' or data.get('format_version') != 1:
            note = ' (format が vc-profile / 1 ではないので、ジョイスティックは読みません)'
        self.override_path, over = read_cockpit_overrides(path)       # 0.1.11: コクピットで変えた値を重ねる
        self.overrides = {}
        self.override_seen = dict(over)                               # 0.1.12
        self.override_mtime = _mtime(cockpit_override_path(path))
        st = self.settings(create=bool(over))
        if over and st is not None:
            for k, v in over.items():
                if st.get(k, _NO_VALUE) != v:
                    st[k] = v
                    self.overrides[k] = v
            if self.overrides:
                note += ' / コクピットで変えた設定 {} 個を重ねて出しています ({})。保存するとプロファイルに入ります'.format(
                    len(self.overrides), ', '.join(sorted(self.overrides)))
        return True, '読み込みました: {}{}'.format(os.path.basename(path), note)

    def save(self, path=None):
        """書く。返り値 = (成功か, 1 行)。"""
        path = path or self.path
        if not path:
            return False, '保存先がありません'
        try:
            bak = write_profile_file(path, self.data)
        except Exception as e:
            return False, '保存できません: {}: {}'.format(os.path.basename(path), e)
        dropped = 0
        if self.overrides and self.override_path and os.path.basename(path) == os.path.basename(self.path or ''):
            dropped = drop_cockpit_overrides(self.override_path, self.overrides)   # 0.1.11: プロファイルに入れたので users/ から消す
            self.overrides = {}
        self.path = path
        self.dirty = False
        return True, '保存しました: {}{}{}。ジョイスティックが読み直したとき (N キーで切り替え、または再起動) に効きます'.format(
            os.path.basename(path), ' (古い中身は .bak に写しました)' if bak else '',
            ' (コクピットで変えた設定 {} 個をプロファイルに入れ、users/ から消しました)'.format(dropped) if dropped else '')

    def poll_overrides(self):
        """0.1.12: users/ のファイルが変わっていたら、コクピットが新しく変えた値を settings に重ねる。
        返り値 = 変わったキーの一覧 (変わらなければ空)。"""
        if not self.path:
            return []
        p = cockpit_override_path(self.path)
        m = _mtime(p)
        if m == self.override_mtime:
            return []
        self.override_mtime = m
        _, over = read_cockpit_overrides(self.path)
        changed = []
        st = self.settings(create=bool(over))
        if st is not None:
            for k, v in over.items():
                if self.override_seen.get(k, _NO_VALUE) == v:
                    continue                   # 前に見たのと同じ (窓で直した値を、古い users/ の値で戻さない)
                if st.get(k, _NO_VALUE) != v:
                    st[k] = v
                    changed.append(k)
                self.overrides[k] = v
        self.override_seen = dict(over)
        if p:
            self.override_path = p
        return changed

    def settings(self, create=False):
        """settings の dict を返す。無ければ create=True で作る。dict でなければ None。"""
        s = self.data.get('settings')
        if isinstance(s, dict):
            return s
        if s is None and create:
            s = collections.OrderedDict()
            self.data['settings'] = s
            return s
        return None


# ------------------------------------------------------------------------------
# パネルの表を触る道具 (data['panels'] の中を探す)
# ------------------------------------------------------------------------------
def panel_root_name(data):
    p = data.get('panels')
    if isinstance(p, dict) and isinstance(p.get('left_game'), dict):
        return str(p['left_game'].get('root', 'main'))
    return 'main'


def get_side(data, side, create=False):
    """side = 'left' か 'right'。そのパネルの dict を返す。create=True なら無いときに作る。"""
    panels = data.get('panels')
    if not isinstance(panels, dict):
        if not create:
            return None
        panels = collections.OrderedDict()
        data['panels'] = panels
    key = 'left_game' if side == 'left' else 'right_game'
    sd = panels.get(key)
    if not isinstance(sd, dict):
        if not create:
            return None
        sd = collections.OrderedDict()
        if side == 'left':
            sd['root'] = 'main'
            sd['folders'] = collections.OrderedDict()
            sd['folders']['main'] = collections.OrderedDict()
        else:
            sd['items'] = collections.OrderedDict()
        panels[key] = sd
    return sd


def get_folders(data, create=False):
    """左パネルの folders (dict) を返す。"""
    sd = get_side(data, 'left', create)
    if sd is None:
        return None
    f = sd.get('folders')
    if not isinstance(f, dict):
        if not create:
            return None
        f = collections.OrderedDict()
        sd['folders'] = f
    return f


def get_table(data, side, fname, create=False):
    """階層 1 つ分の {スロット: 項目} を返す。右は fname を見ない。"""
    if side == 'left':
        folders = get_folders(data, create)
        if folders is None:
            return None
        t = folders.get(fname)
        if not isinstance(t, dict):
            if not create:
                return None
            t = collections.OrderedDict()
            folders[fname] = t
        return t
    sd = get_side(data, 'right', create)
    if sd is None:
        return None
    t = sd.get('items')
    if not isinstance(t, dict):
        if not create:
            return None
        t = collections.OrderedDict()
        sd['items'] = t
    return t


def is_root_level(data, side, fname):
    return side == 'right' or fname == panel_root_name(data)


def valid_slots(table, is_root):
    """_joystick.py が捨てずに残す番号 (1〜8、下の階層の 1 は除く) を数字順で返す。"""
    out = []
    for slot in table:
        s = str(slot)
        if s not in [str(i) for i in range(1, PANEL_SLOT_MAX + 1)]:
            continue
        if not is_root and s == PANEL_BACK_SLOT:
            continue
        if not isinstance(table[slot], dict):
            continue
        out.append(s)
    return sorted(out, key=_slot_sort_key)


def level_entries(data, side, fname, with_parts=False):
    """見本用: その階層の 1〜n 番を [(文字, 種類)] で返す。種類 = item/folder/none/rest/missing/back。
    with_parts=True なら [(文字, 種類, 印つきの部品の並び)] (0.1.4。印は label_parts を見る)。"""
    table = get_table(data, side, fname)
    if table is None:
        return []
    root = is_root_level(data, side, fname)
    vs = valid_slots(table, root)
    n = len(vs) + (0 if root else 1)
    out = []
    gside, gmap = glyph_settings(data)

    def add(text, kind, row):
        if with_parts:
            out.append((text, kind, label_parts(text, row, gside, gmap) if row is not None else [('t', text)]))
        else:
            out.append((text, kind))

    for k in range(1, n + 1):
        if not root and k == 1:
            add('BACK', 'back', None)
            continue
        row = table.get(str(k))
        if not isinstance(row, dict):
            add('', 'missing', None)
            continue
        t = row.get('type')
        if t == 'NONE':
            kind = 'none'
        elif t == 'REST':
            kind = 'rest'
        elif row.get('folder') is not None:
            kind = 'folder'
        else:
            kind = 'item'
        add(str(row.get('label', '')), kind, row)
    return out


# ------------------------------------------------------------------------------
# 警告の判定 (load_input_profile / _read_panel_side と同じ決まり)
# ------------------------------------------------------------------------------
def _is_int(v):
    return isinstance(v, int) and not isinstance(v, bool)


def _is_num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _check_item(where, row, is_left, out):
    known = set(ITEM_KEY_ORDER)
    for k in row:
        if k not in known:
            out.append(('warn', where, "知らないキー '{}' (そのまま残します)".format(k)))
    t = row.get('type')
    if t is not None and t not in ('NONE', 'REST'):
        out.append(('warn', where, "type は 'NONE' か 'REST' だけです ({!r})".format(t)))
    label = row.get('label')
    if label is not None:
        bad = sorted(set(c for c in label_plain_chars(label) if c not in LABEL_OK_CHARS))
        if bad:
            out.append(('info', where, 'ラベルに HUD の文字で出せない字があります: {} (A-Z 0-9 空白 / . - + だけ)'.format(' '.join(bad)[:20])))
        for kind, val in split_label_tokens(label):
            if kind == 'u':
                out.append(('warn', where, '知らない印 {} (字としてそのまま描かれます。使える名前: {})'.format(val, ' '.join(GLYPH_NAMES))))
    if 'glyph' in row and row['glyph'] is not False and not (isinstance(row['glyph'], str) and row['glyph'] in GLYPH_NAMES):
        out.append(('warn', where, 'glyph は false か印の名前 ({}) です ({!r})'.format(' '.join(GLYPH_NAMES), row['glyph'])))
    if 'folder' in row and not is_left:
        out.append(('warn', where, '右パネルの項目に folder は書けません (捨てられます)'))
    if 'exec' in row:
        if is_left:
            out.append(('warn', where, "exec は右パネルだけの項目です (左では効きません)"))
        elif row['exec'] not in ('tilt', 'trigger'):
            out.append(('warn', where, "exec は 'tilt' か 'trigger' です ({!r})".format(row['exec'])))
    for k in ('hold', 'block_a', 'latch'):
        if k in row and not isinstance(row[k], bool):
            out.append(('warn', where, '{} は true / false です ({!r})'.format(k, row[k])))
    if 'hud' in row and str(row['hud']).strip().upper() not in _CHECK_HUD_MARKS:
        out.append(('warn', where, "hud は MNVR か BRAKE か、通知の段の名前 ({}) です ({!r})".format(
            ' / '.join(_CHECK_HUD_MARKS[len(HUD_MARKS):]) or 'プロファイルの hud.indicators', row['hud'])))
    cmd = row.get('command')
    args = row.get('args')
    if args is not None and not isinstance(args, dict):
        out.append(('warn', where, 'args は { } の形で書いてください'))
        args = None
    args = args or {}
    if cmd is None:
        if args:
            out.append(('info', where, 'command が無いので args は使われません'))
        return
    if cmd not in PANEL_COMMANDS:
        out.append(('warn', where, "パネルの項目に書ける命令は {} だけです ({!r})".format(', '.join(PANEL_COMMANDS), cmd)))
        return
    if cmd == 'vjoy_button':
        nums = None
        if isinstance(args.get('buttons'), list):
            nums = args['buttons']
        elif 'button' in args:
            nums = [args['button']]
        if not nums:
            out.append(('warn', where, 'vjoy_button に button か buttons がありません'))
        else:
            for b in nums:
                if not _is_int(b) or b < 1 or b > 128:
                    out.append(('warn', where, 'ボタン番号は 1〜128 の整数です ({!r})'.format(b)))
    elif cmd == 'brake':
        for k in args:
            if k not in KNOWN_BRAKE_ARGS:
                out.append(('warn', where, "brake の args に知らないキー '{}'".format(k)))
        for s in BRAKE_ARG_SPECS:
            k = s['key'][len('brake.'):]
            if k not in args:
                continue
            v = args[k]
            if s['kind'] == 'choice':
                if v not in s['choices']:
                    out.append(('warn', where, '{} は {} のどれかです ({!r})'.format(k, '/'.join(s['choices']), v)))
            elif not _is_num(v) or v < s['lo'] or v > s['hi']:
                out.append(('warn', where, '{} は {}〜{} の数です ({!r})'.format(k, s['lo'], s['hi'], v)))
    elif cmd == 'cruise':
        act = args.get('action', 'toggle')
        if act not in CRUISE_ACTIONS:
            out.append(('warn', where, "cruise の action は {} のどれかです ({!r})".format(', '.join(CRUISE_ACTIONS), act)))
    elif cmd == 'key':
        names = key_args_names(args)
        if not names:
            out.append(('warn', where, 'key に key か keys がありません'))
        for k in names:
            if not is_key_name(k):
                out.append(('warn', where, '知らないキーの名前です ({!r})'.format(k)))


def _check_table(side_label, fname, table, root, is_left, out):
    """階層 1 つ分。_read_panel_side と同じ決まりで、捨てられる行と届かない番号を数える。"""
    kept = []
    for slot in table:
        s = str(slot)
        where = '{} {}/{}'.format(side_label, fname, s)
        if s == '0':
            out.append(('warn', where, "スロット '0' は中央 (何もしない) なので書けません。捨てられます"))
            continue
        if s not in [str(i) for i in range(1, PANEL_SLOT_MAX + 1)]:
            out.append(('warn', where, "スロット '{}' は使えません (1〜{} だけ)。捨てられます".format(s, PANEL_SLOT_MAX)))
            continue
        if not root and s == PANEL_BACK_SLOT:
            out.append(('warn', where, "下の階層の '1' は「戻る」の予約なので書けません。捨てられます"))
            continue
        row = table[slot]
        if not isinstance(row, dict):
            out.append(('warn', where, '項目は { } の形で書いてください。捨てられます'))
            continue
        kept.append(s)
        _check_item(where, row, is_left, out)
    n = len(kept) + (0 if root else 1)
    for s in sorted(kept, key=_slot_sort_key):
        if int(s) > n:
            out.append(('warn', '{} {}/{}'.format(side_label, fname, s),
                        '届きません (項目は {} 個なので 1〜{} 番だけ選べる。空きは NONE で埋める)'.format(n, n)))
    return kept


def validate_panels(data):
    """プロファイルの panels を調べて [(重さ, 場所, 文)] を返す。重さ = 'error' / 'warn' / 'info'。"""
    global _CHECK_HUD_MARKS
    out = []
    if not isinstance(data, dict):
        return [('error', '全体', 'プロファイルの外側が { } の形ではありません')]
    _CHECK_HUD_MARKS = hud_mark_options(data)          # 0.1.15: 通知の段の名前も hud に書ける
    if len(indicator_list(data)) > IND_SLOTS:
        out.append(('warn', IND_KEY, '通知の段は {} 個まで HUD に出ます ({} 個目からは出ません)'.format(IND_SLOTS, IND_SLOTS + 1)))
    panels = data.get('panels')
    if panels is None:
        return [('info', 'panels', 'panels がありません (パネル無しで動きます)')]
    if not isinstance(panels, dict):
        return [('error', 'panels', "panels は {'left_game': ..., 'right_game': ...} の形で書いてください")]
    for k in panels:
        if k not in ('left_game', 'right_game'):
            out.append(('warn', 'panels', "知らないキー '{}' (そのまま残します)".format(k)))
    if 'left_game' in panels:
        side = panels['left_game']
        if not isinstance(side, dict):
            out.append(('error', 'left_game', 'パネルの中身は { } の形で書いてください'))
        else:
            for k in side:
                if k not in ('root', 'folders', 'latch'):
                    out.append(('warn', 'left_game', "知らないキー '{}'".format(k)))
            if 'latch' in side and not isinstance(side['latch'], bool):
                out.append(('warn', 'left_game', 'latch は true / false です ({!r})'.format(side['latch'])))
            root = str(side.get('root', 'main'))
            folders = side.get('folders') or {}
            if not isinstance(folders, dict):
                out.append(('error', 'left_game', 'folders は {フォルダ名: {スロット: 項目}} の形で書いてください'))
            else:
                if root not in folders:
                    out.append(('warn', 'left_game', "ルートのフォルダ '{}' がありません (空のルートとして動きます)".format(root)))
                tables = {}
                for fname in folders:
                    if not isinstance(folders[fname], dict):
                        out.append(('warn', 'left ' + str(fname), 'フォルダは {スロット: 項目} の形で書いてください。捨てられます'))
                        continue
                    kept = _check_table('left', fname, folders[fname], fname == root, True, out)
                    tables[fname] = dict((s, folders[fname][s]) for s in kept)
                _check_folder_links(root, tables, out)
    if 'right_game' in panels:
        side = panels['right_game']
        if not isinstance(side, dict):
            out.append(('error', 'right_game', 'パネルの中身は { } の形で書いてください'))
        else:
            for k in side:
                if k not in ('items', 'latch'):
                    out.append(('warn', 'right_game', "知らないキー '{}'{}".format(
                        k, ' (右パネルにフォルダは書けません。捨てられます)' if k == 'folders' else '')))
            if 'latch' in side and not isinstance(side['latch'], bool):
                out.append(('warn', 'right_game', 'latch は true / false です ({!r})'.format(side['latch'])))
            items = side.get('items') or {}
            if not isinstance(items, dict):
                out.append(('error', 'right_game', 'items は {スロット: 項目} の形で書いてください'))
            else:
                _check_table('right', 'items', items, True, False, out)
    return out


def _check_folder_links(root, tables, out):
    """folder の指す先が無い・循環している・ルートから届かないフォルダを調べる。"""
    seen = set([root])

    def visit(name, path):
        for slot in sorted(tables.get(name, {}).keys(), key=_slot_sort_key):
            row = tables[name][slot]
            target = row.get('folder')
            if target is None:
                continue
            target = str(target)
            where = 'left {}/{}'.format(name, slot)
            if target not in tables:
                out.append(('warn', where, "folder が指す '{}' がありません。この行は捨てられます".format(target)))
            elif target in path:
                out.append(('warn', where, "folder '{}' が循環しています。この行は捨てられます".format(target)))
            else:
                seen.add(target)
                visit(target, path + [target])

    visit(root, [root])
    for fname in tables:
        if fname not in seen:
            out.append(('info', 'left ' + str(fname), 'ルートから届かないフォルダです'))


# ------------------------------------------------------------------------------
# ログの追いかけ (wx に頼らない)
# ------------------------------------------------------------------------------
class LogTail(object):
    """ファイルの終わりを追いかけて、足された行を返す。縮んだら (= ジョイスティックの再起動) 先頭から読み直す。"""

    def __init__(self, path):
        self.path = path
        self.pos = 0
        self.partial = b''
        self.started = False
        self.skip_first = False
        self.had_file = False

    def poll(self):
        """返り値 = (ファイルがあるか, 最初から読み直したか, 新しい行のリスト)。ファイルの読み書きの失敗は例外のまま返す。"""
        try:
            size = os.path.getsize(self.path)
        except OSError:
            reset = self.had_file
            self.had_file = False
            self.pos = 0
            self.partial = b''
            self.started = False
            return False, reset, []
        self.had_file = True
        reset = False
        if not self.started:
            self.started = True
            if size > LOG_FIRST_READ_MAX_BYTES:
                self.pos = size - LOG_FIRST_READ_MAX_BYTES
                self.skip_first = True
            else:
                self.pos = 0
        elif size < self.pos:
            reset = True
            self.pos = 0
            self.partial = b''
            self.skip_first = False
        if size == self.pos:
            return True, reset, []
        with open(self.path, 'rb') as f:
            f.seek(self.pos)
            chunk = f.read(min(size - self.pos, LOG_READ_CHUNK_BYTES))
        self.pos += len(chunk)
        parts = (self.partial + chunk).split(b'\n')
        self.partial = parts.pop()
        if self.skip_first:
            if parts:
                parts.pop(0)
                self.skip_first = False
            else:
                self.partial = b''
        lines = [p.decode('utf-8', 'replace').rstrip('\r') for p in parts]
        return True, reset, lines


# ==============================================================================
# wx の部品
# ==============================================================================
def _gray(st):
    st.SetForegroundColour(wx.Colour(*GRAY))
    return st


def _bold(st):
    f = st.GetFont()
    f.SetWeight(wx.FONTWEIGHT_BOLD)
    st.SetFont(f)
    return st


def parse_intlistn(text, n):
    """'1,2,3' -> [1, 2, 3]。空欄は None。形が違えば ValueError (各 1〜128 の整数 n 個)。"""
    raw = str(text).replace('、', ',').replace(',', ' ').replace('[', ' ').replace(']', ' ').split()
    if not raw:
        return None
    nums = [int(x) for x in raw]
    if len(nums) != n or any(x < 1 or x > 128 for x in nums):
        raise ValueError(text)
    return nums


def parse_intlist4(text):
    """'1,2,3,4' -> [1, 2, 3, 4]。空欄は None。形が違えば ValueError (各 1〜128 の整数 4 つ)。"""
    return parse_intlistn(text, 4)


_PAD_FONT = {'tried': False, 'face': None}


def load_pad_font():
    """印の字体を読んで、字体の名前を返す。読めなければ None (そのとき印は [A] のような名前で出す)。1 回だけ試す。
    wx.Font.AddPrivateFont は wx 4.1 以上。無ければ AttributeError なので、その旨を 1 行出して名前の表示にする。"""
    if _PAD_FONT['tried']:
        return _PAD_FONT['face']
    _PAD_FONT['tried'] = True
    for path in GLYPH_FONT_PATHS:
        if not os.path.exists(path):
            continue
        try:
            ok = wx.Font.AddPrivateFont(path)
            fam = _font_family_name(path)
            if ok is False or not fam:
                print('[VC] 印の字体を登録できません: {}'.format(path))
                continue
            f = wx.Font(10, wx.FONTFAMILY_DEFAULT, wx.FONTSTYLE_NORMAL, wx.FONTWEIGHT_NORMAL, False, fam)
            if f.IsOk() and f.GetFaceName().lower() == fam.lower():
                _PAD_FONT['face'] = fam
                return fam
            print('[VC] 印の字体が使えません (名前が合わない): {}'.format(fam))
        except Exception as e:
            print('[VC] 印の字体を読めません (wx 4.1 以上が要ります): {}'.format(e))
    return None


def make_pad_font(size):
    """印の字体の wx.Font。読めていなければ None。"""
    face = load_pad_font()
    if not face:
        return None
    try:
        return wx.Font(size, wx.FONTFAMILY_DEFAULT, wx.FONTSTYLE_NORMAL, wx.FONTWEIGHT_NORMAL, False, face)
    except Exception:
        return None


def _fmt_default(v):
    if v is None:
        return 'null'
    if isinstance(v, list):
        return json.dumps(v)
    if isinstance(v, dict):
        return json.dumps(v, ensure_ascii=False)
    if v is True:
        return 'true'
    if v is False:
        return 'false'
    return str(v)


class ParamRow(wx.Panel):
    """設定 1 つぶんの行: [書く] キー名 / 部品 / 既定値 / 1 行の説明。
    書くのチェックを外すと、部品は灰色で既定値を見せるだけ (= ファイルにキーを書かない)。"""

    def __init__(self, parent, spec, on_change, write_label='プロファイルに書く', strip_prefix=''):
        wx.Panel.__init__(self, parent)
        self.spec = spec
        self.on_change = on_change
        self.loading = False
        shown = spec['key'][len(strip_prefix):] if strip_prefix and spec['key'].startswith(strip_prefix) else spec['key']
        self.chk = wx.CheckBox(self, label=write_label)
        title = _bold(wx.StaticText(self, label='{}   {}'.format(shown, spec['title'])))
        self.ctrl = self._make_ctrl(spec)
        self.nullchk = None
        if spec['kind'] == 'floatnull':
            self.nullchk = wx.CheckBox(self, label='数値を使う (外すと null)')
        self.state = _gray(wx.StaticText(self, label=''))
        help_st = _gray(wx.StaticText(self, label=spec['help']))
        top = wx.BoxSizer(wx.HORIZONTAL)
        top.Add(self.chk, 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 10)
        top.Add(title, 0, wx.ALIGN_CENTER_VERTICAL)
        mid = wx.BoxSizer(wx.HORIZONTAL)
        mid.AddSpacer(24)
        if self.nullchk is not None:
            mid.Add(self.nullchk, 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 8)
        mid.Add(self.ctrl, 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 10)
        mid.Add(self.state, 0, wx.ALIGN_CENTER_VERTICAL)
        v = wx.BoxSizer(wx.VERTICAL)
        v.Add(top, 0, wx.TOP, 4)
        v.Add(mid, 0, wx.TOP, 2)
        v.Add(help_st, 0, wx.LEFT | wx.TOP, 24)
        self.SetSizer(v)
        self.chk.Bind(wx.EVT_CHECKBOX, self._on_event)
        if self.nullchk is not None:
            self.nullchk.Bind(wx.EVT_CHECKBOX, self._on_event)
        kind = spec['kind']
        if kind == 'choice':
            self.ctrl.Bind(wx.EVT_CHOICE, self._on_event)
        elif kind == 'bool':
            self.ctrl.Bind(wx.EVT_CHECKBOX, self._on_event)
        elif kind == 'int':
            self.ctrl.Bind(wx.EVT_SPINCTRL, self._on_event)
            self.ctrl.Bind(wx.EVT_TEXT, self._on_event)
        elif kind in ('intlist4_or_null', 'glyphmap', 'text'):
            self.ctrl.Bind(wx.EVT_TEXT, self._on_event)
        else:
            self.ctrl.Bind(wx.EVT_SPINCTRLDOUBLE, self._on_event)
            self.ctrl.Bind(wx.EVT_TEXT, self._on_event)

    def _make_ctrl(self, spec):
        kind = spec['kind']
        if kind == 'intlist4_or_null':
            self.last_list = None
            return wx.TextCtrl(self, size=(160, -1))
        if kind == 'glyphmap':
            self.last_list = spec['default']
            return wx.TextCtrl(self, size=(560, -1))
        if kind == 'choice':
            return wx.Choice(self, choices=list(spec['choices']))
        if kind == 'text':                                   # 0.1.16: HUD に出す文字 (大文字にする)
            return wx.TextCtrl(self, size=(200, -1))
        if kind == 'bool':
            return wx.CheckBox(self, label='true')
        if kind == 'int':
            return wx.SpinCtrl(self, min=int(spec['lo']), max=int(spec['hi']), initial=int(spec['default']), size=(120, -1))
        c = wx.SpinCtrlDouble(self, min=spec['lo'], max=spec['hi'], initial=0.0, inc=spec['step'], size=(130, -1))
        c.SetDigits(3)
        return c

    def get_value(self):
        kind = self.spec['kind']
        if kind == 'choice':
            i = self.ctrl.GetSelection()
            return self.ctrl.GetString(i) if i != wx.NOT_FOUND else self.spec['default']
        if kind == 'bool':
            return bool(self.ctrl.GetValue())
        if kind == 'text':
            v = self.ctrl.GetValue().strip().upper()
            return v if v and all(c in LABEL_OK_CHARS for c in v) else self.spec['default']
        if kind == 'int':
            return int(self.ctrl.GetValue())
        if kind == 'intlist4_or_null':
            try:
                self.last_list = parse_intlist4(self.ctrl.GetValue())
            except Exception:
                pass                # 形が悪い間は、最後に正しかった値のまま
            return self.last_list
        if kind == 'glyphmap':
            try:
                self.last_list = parse_glyph_map(self.ctrl.GetValue())
            except Exception:
                pass                # 形が悪い間は、最後に正しかった値のまま
            return self.last_list
        if kind == 'floatnull' and not self.nullchk.GetValue():
            return None
        return float(round(self.ctrl.GetValue(), 4))

    def set_value(self, v):
        kind = self.spec['kind']
        if kind == 'choice':
            i = self.ctrl.FindString(str(v))
            if i == wx.NOT_FOUND:
                raise ValueError(v)
            self.ctrl.SetSelection(i)
        elif kind == 'bool':
            if not isinstance(v, bool):
                raise ValueError(v)
            self.ctrl.SetValue(v)
        elif kind == 'text':
            if not isinstance(v, str):
                raise ValueError(v)
            self.ctrl.ChangeValue(v)
        elif kind == 'int':
            if not _is_int(v):
                raise ValueError(v)
            self.ctrl.SetValue(v)
        elif kind == 'intlist4_or_null':
            if v is None:
                self.ctrl.ChangeValue('')
            else:
                if not isinstance(v, list) or len(v) != 4 or not all(_is_int(n) and 1 <= n <= 128 for n in v):
                    raise ValueError(v)
                self.ctrl.ChangeValue(', '.join(str(n) for n in v))
            self.last_list = v
        elif kind == 'glyphmap':
            check_glyph_map(v)
            self.ctrl.ChangeValue(json.dumps(v, ensure_ascii=False))
            self.last_list = v
        else:
            if kind == 'floatnull':
                self.nullchk.SetValue(v is not None)
                if v is None:
                    self.ctrl.SetValue(0.0)
                    return
            if not _is_num(v):
                raise ValueError(v)
            self.ctrl.SetValue(float(v))

    def load(self, present, value):
        """ファイルの状態を出す。present = キーが書いてあるか。値が型に合わなければ既定値を見せる。"""
        self.loading = True
        try:
            ok = False
            if present:
                try:
                    self.set_value(value)
                    ok = True
                except Exception:
                    ok = False
            if not ok:
                self.set_value(self.spec['default'])
            self.chk.SetValue(bool(present))
            self._refresh()
        finally:
            self.loading = False

    def _refresh(self):
        on = self.chk.GetValue() and self.IsEnabled()
        self.ctrl.Enable(on)
        if self.nullchk is not None:
            self.nullchk.Enable(on)
            if self.spec['kind'] == 'floatnull':
                self.ctrl.Enable(on and self.nullchk.GetValue())
        d = _fmt_default(self.spec['default'])
        if self.spec['kind'] == 'intlist4_or_null':
            try:
                parse_intlist4(self.ctrl.GetValue())
            except Exception:
                d = '{}   入力が正しくありません (1〜128 の整数を 4 つ)'.format(d)
        if self.spec['kind'] == 'glyphmap':
            try:
                parse_glyph_map(self.ctrl.GetValue())
            except Exception:
                d = '{}   入力が正しくありません ({{"5": "LB"}} の形。番号 1〜128、印は {})'.format(d, ' '.join(GLYPH_NAMES))
        if self.chk.GetValue():
            self.state.SetLabel('既定値: {}'.format(d))
        else:
            self.state.SetLabel('(既定)  既定値: {}'.format(d))
        self.Layout()

    def set_active(self, flag):
        """行ごと使えなくする / 戻す。"""
        self.Enable(flag)
        self.chk.Enable(flag)
        self._refresh()

    def _on_event(self, event):
        event.Skip()
        if self.loading:
            return
        self._refresh()
        self.on_change(self)


# ------------------------------------------------------------------------------
# タブ 1: ログ
# ------------------------------------------------------------------------------
class LogTab(wx.Panel):
    def __init__(self, parent, frame, log_path=None):
        wx.Panel.__init__(self, parent)
        self.frame = frame
        self.tail = LogTail(log_path or LOG_PATH)
        self.log_path = log_path or LOG_PATH
        self.lines = []
        self.paused = False
        self.exists = None
        self.flt = ''

        self.txt = wx.TextCtrl(self, style=wx.TE_MULTILINE | wx.TE_READONLY | wx.TE_DONTWRAP | wx.TE_RICH2)
        self.txt.SetFont(wx.Font(10, wx.FONTFAMILY_TELETYPE, wx.FONTSTYLE_NORMAL, wx.FONTWEIGHT_NORMAL))
        try:                            # 黒い背景に明るい文字 (警告は黄、エラーは薄い赤)
            self.txt.SetBackgroundColour(wx.Colour(*LOG_BG))
            self.txt.SetForegroundColour(wx.Colour(*LOG_FG))
            self._set_log_colour(LOG_FG)
        except Exception:
            pass
        self.hint = _gray(wx.StaticText(self, label='ジョイスティックを起動するとここにログが出ます'))
        self.filter_box = wx.TextCtrl(self, size=(200, -1))
        self.btn_pause = wx.ToggleButton(self, label='一時停止')
        self.btn_clear = wx.Button(self, label='消す')
        self.btn_open = wx.Button(self, label='フォルダを開く')

        bar = wx.BoxSizer(wx.HORIZONTAL)
        bar.Add(wx.StaticText(self, label='絞り込み:'), 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 6)
        bar.Add(self.filter_box, 0, wx.RIGHT, 12)
        bar.Add(self.btn_pause, 0, wx.RIGHT, 6)
        bar.Add(self.btn_clear, 0, wx.RIGHT, 6)
        bar.Add(self.btn_open, 0, wx.RIGHT, 12)
        bar.Add(_gray(wx.StaticText(self, label='例: [Panel]  (表示だけ消します。ファイルは消えません)')), 0, wx.ALIGN_CENTER_VERTICAL)
        v = wx.BoxSizer(wx.VERTICAL)
        v.Add(bar, 0, wx.ALL, 8)
        v.Add(self.hint, 0, wx.LEFT | wx.BOTTOM, 10)
        v.Add(self.txt, 1, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 8)
        self.SetSizer(v)

        self.filter_box.Bind(wx.EVT_TEXT, self.on_filter)
        self.btn_pause.Bind(wx.EVT_TOGGLEBUTTON, self.on_pause)
        self.btn_clear.Bind(wx.EVT_BUTTON, self.on_clear)
        self.btn_open.Bind(wx.EVT_BUTTON, self.on_open)
        self.timer = wx.Timer(self)
        self.Bind(wx.EVT_TIMER, self.on_timer, self.timer)
        self.timer.Start(LOG_POLL_MS)

    def stop(self):
        try:
            self.timer.Stop()
        except Exception:
            pass

    def add_note(self, text):
        """この窓からの 1 行を、ログの表示に足す (ファイルには書かない)。"""
        try:
            line = '[VC-GUI] ' + text
            self.lines.append(line)
            if not self.paused and (not self.flt or self.flt.lower() in line.lower()):
                self._append_lines([line])
        except Exception:
            pass

    def _set_log_colour(self, rgb):
        self.txt.SetDefaultStyle(wx.TextAttr(wx.Colour(*rgb), wx.Colour(*LOG_BG)))

    def _append_lines(self, lines):
        """行を足す。警告・エラーの行は色を変える。"""
        for line in lines:
            low = line.lower()
            if 'error' in low or 'exception' in low or 'traceback' in low or 'エラー' in line:
                rgb = LOG_ERR
            elif 'warn' in low or '警告' in line:
                rgb = LOG_WARN
            else:
                rgb = LOG_FG
            try:
                self._set_log_colour(rgb)
            except Exception:
                pass
            self.txt.AppendText(line + '\n')
        try:
            self._set_log_colour(LOG_FG)
        except Exception:
            pass
        self.txt.ShowPosition(self.txt.GetLastPosition())

    def _visible_lines(self, lines):
        if not self.flt:
            return lines
        f = self.flt.lower()
        return [l for l in lines if f in l.lower()]

    def refresh_view(self):
        shown = self._visible_lines(self.lines)
        self.txt.Freeze()
        try:
            self.txt.SetValue('')
            self._append_lines(shown)
        finally:
            self.txt.Thaw()

    def on_timer(self, event):
        try:
            exists, reset, new_lines = self.tail.poll()
        except Exception as e:
            self.frame.set_status('ログを読めません: {}'.format(e))
            return
        if exists != self.exists:
            self.exists = exists
            self.hint.Show(not exists)
            self.Layout()
        if reset:
            self.lines = []
            if not self.paused:
                self.refresh_view()
            self.frame.set_status('ログが空になりました (ジョイスティックの起動)。先頭から読み直します')
        if not new_lines:
            return
        self.lines.extend(new_lines)
        over = len(self.lines) > LOG_MAX_LINES + 200
        if over:
            self.lines = self.lines[-LOG_MAX_LINES:]
        if self.paused:
            return
        if over:
            self.refresh_view()
            return
        shown = self._visible_lines(new_lines)
        if shown:
            self._append_lines(shown)

    def on_filter(self, event):
        self.flt = self.filter_box.GetValue().strip()
        if not self.paused:
            self.refresh_view()

    def on_pause(self, event):
        self.paused = self.btn_pause.GetValue()
        self.btn_pause.SetLabel('再開' if self.paused else '一時停止')
        if not self.paused:
            self.refresh_view()
        self.frame.set_status('ログの表示を止めています (裏では読み続けます)' if self.paused else 'ログの表示を再開しました')

    def on_clear(self, event):
        self.lines = []
        self.txt.SetValue('')
        self.frame.set_status('表示を消しました (ファイルは消えていません)')

    def on_open(self, event):
        folder = os.path.dirname(self.log_path)
        try:
            if sys.platform == 'win32':
                os.startfile(folder)
            else:
                self.frame.set_status('フォルダを開けるのは Windows だけです: {}'.format(folder))
        except Exception as e:
            self.frame.set_status('フォルダを開けません: {}'.format(e))


# ------------------------------------------------------------------------------
# タブ 2: 設定 (古い configurator.py と同じ項目。PadConfig 経由)
# ------------------------------------------------------------------------------
CONFIG_ITEMS = [
    # (PadConfig の属性名, 種類, 英語の元の文, 日本語)
    ('trigger_pre_press_button', 'bool', 'Triggers pre press button', 'トリガーを軽く押したときのボタン'),
    ('trigger_press_button', 'bool', 'Triggers press button', 'トリガーを引き切ったときのボタン'),
    ('multibutton_trackpad', 'bool', '5 Button touchpad', 'タッチパッドを 5 つのボタンにする'),
    ('multibutton_trackpad_center_haptic', 'bool', 'Haptic feedback for trackpad button zones', 'タッチパッドの区画で振動させる'),
    ('touchpad_always_updates', 'bool', 'Touchpad mapping to axis while untouched (axis move to center when released)',
     '触っていないときも軸に出す (離すと軸が中央に戻る)'),
    ('vertical_wheel', 'bool', 'Steering wheel is vertical', 'ハンドルを縦に置く'),
    ('joystick_updates_only_when_grabbed', 'bool', 'Joystick moves only when grabbed (by right grip)', 'つかんでいる間だけスティックが動く (右グリップ)'),
    ('joystick_grabbing_switch', 'bool', 'Joystick grab is a switch', 'つかむ操作をスイッチにする'),
    ('edit_mode', 'bool', 'Layout edit mode', '配置の編集モード'),
    ('wheel_grabbed_by_grip', 'bool', 'Manual wheel grabbing', 'ハンドルを手でつかむ'),
    ('wheel_grabbed_by_grip_toggle', 'bool', 'Continuous (index, checked) or toggle (vive) wheel gripping',
     '握り続ける (index、チェックあり) / 切り替え (vive)'),
    ('wheel_show_wheel', 'bool', 'Show Wheel Overlay', 'ハンドルのオーバーレイを出す'),
    ('wheel_show_hands', 'bool', 'Show Hands Overlay', '手のオーバーレイを出す'),
    ('wheel_degrees', 'int', 'Wheel Degrees', 'ハンドルの回る角度 (度)'),
    ('wheel_centerforce', 'int', 'Center Force', '中央に戻す力'),
]
CONFIG_INT_MAX = {'wheel_degrees': 10000, 'wheel_centerforce': 100}


class ConfigTab(wx.Panel):
    def __init__(self, parent, frame):
        wx.Panel.__init__(self, parent)
        self.frame = frame
        self.config = None
        self.ctrls = collections.OrderedDict()
        self.loading = False
        v = wx.BoxSizer(wx.VERTICAL)
        self.msg = _gray(wx.StaticText(self, label=''))
        v.Add(self.msg, 0, wx.ALL, 8)
        box = wx.StaticBox(self, label='古い設定 (media/config.json、変えるとすぐ保存)')
        bs = wx.StaticBoxSizer(box, wx.VERTICAL)
        for key, kind, en, jp in CONFIG_ITEMS:
            if kind == 'bool':
                c = wx.CheckBox(self, label='{}   [{}]'.format(jp, en))
                c.Bind(wx.EVT_CHECKBOX, lambda e, k=key: self.on_change(k))
                bs.Add(c, 0, wx.ALL, 3)
            else:
                c = wx.SpinCtrl(self, min=0, max=CONFIG_INT_MAX.get(key, 100), size=(120, -1))
                c.Bind(wx.EVT_SPINCTRL, lambda e, k=key: self.on_change(k))
                c.Bind(wx.EVT_TEXT_ENTER, lambda e, k=key: self.on_change(k))
                row = wx.BoxSizer(wx.HORIZONTAL)
                row.Add(c, 0, wx.RIGHT, 8)
                row.Add(wx.StaticText(self, label='{}   [{}]'.format(jp, en)), 0, wx.ALIGN_CENTER_VERTICAL)
                bs.Add(row, 0, wx.ALL, 3)
            self.ctrls[key] = c
        v.Add(bs, 0, wx.EXPAND | wx.LEFT | wx.RIGHT, 8)
        self.btn_reload = wx.Button(self, label='設定を読み直す')
        self.btn_reload.Bind(wx.EVT_BUTTON, lambda e: self.read_config(ask=False))
        v.Add(self.btn_reload, 0, wx.ALL, 8)
        self.SetSizer(v)
        self.read_config(ask=True)

    def _set_enabled(self, flag):
        for c in self.ctrls.values():
            c.Enable(flag)

    def read_config(self, ask=True):
        """PadConfig を作って値を出す。壊れていたら古い configurator と同じく、既定値で作り直すかを聞く。"""
        if self.config is None:
            try:
                from steam_vr_wheel import PadConfig, ConfigException
            except Exception as e:
                self.msg.SetLabel('steam_vr_wheel を読み込めません: {}'.format(e))
                self._set_enabled(False)
                return
            try:
                self.config = PadConfig()
            except ConfigException as e:
                if not ask:
                    self.msg.SetLabel('設定ファイルのエラー: {}'.format(e))
                    self._set_enabled(False)
                    return
                msg = '設定ファイルのエラー: {}\n既定値で作り直しますか?'.format(e)
                if wx.MessageBox(msg, 'Config Error', wx.YES_NO | wx.ICON_QUESTION) == wx.YES:
                    try:
                        self.config = PadConfig(load_defaults=True)
                    except Exception as e2:
                        self.msg.SetLabel('既定値で作り直せません: {}'.format(e2))
                        self._set_enabled(False)
                        return
                else:
                    self.msg.SetLabel('設定ファイルを読めないので、この画面は使えません')
                    self._set_enabled(False)
                    return
            except Exception as e:
                self.msg.SetLabel('設定を読めません: {}'.format(e))
                self._set_enabled(False)
                return
        self.msg.SetLabel('')
        self._set_enabled(True)
        self.loading = True
        try:
            for key, c in self.ctrls.items():
                try:
                    c.SetValue(getattr(self.config, key))
                except Exception as e:
                    self.frame.set_status('設定 {} を読めません: {}'.format(key, e))
        finally:
            self.loading = False

    def on_change(self, key):
        if self.loading or self.config is None:
            return
        try:
            setattr(self.config, key, self.ctrls[key].GetValue())
            self.frame.set_status('設定を保存しました: {}'.format(key))
        except Exception as e:
            self.frame.set_status('設定を保存できません: {}: {}'.format(key, e))


# ------------------------------------------------------------------------------
# タブ 3: プロファイル (settings)
# ------------------------------------------------------------------------------
class SettingsTab(wx.Panel):
    def __init__(self, parent, frame):
        wx.Panel.__init__(self, parent)
        self.frame = frame
        self.model = frame.model
        self.rows = []
        sc = wx.ScrolledWindow(self)
        sc.SetScrollRate(0, 12)
        v = wx.BoxSizer(wx.VERTICAL)
        self.name_st = _bold(wx.StaticText(sc, label=''))
        v.Add(self.name_st, 0, wx.ALL, 8)
        # プロファイルの見出し (profile の id / name / note)。空にしたらキーごと消す
        self.loading_head = False
        self.head_ctrls = {}
        self.head_box = wx.Panel(sc)
        gs = wx.FlexGridSizer(3, 2, 4, 8)
        for key, title, style, size in (('id', 'id (ファイルを区別する名前)', 0, (700, -1)),
                                         ('name', '名前 (name。一覧と HUD に出る)', 0, (700, -1)),
                                         ('note', 'メモ (note)', wx.TE_MULTILINE, (700, 70))):
            gs.Add(wx.StaticText(self.head_box, label=title), 0, wx.ALIGN_TOP | wx.TOP, 4)
            c = wx.TextCtrl(self.head_box, style=style, size=size)
            gs.Add(c, 0)
            c.Bind(wx.EVT_TEXT, lambda e, k=key: self.on_head_text(e, k))
            self.head_ctrls[key] = c
        self.head_box.SetSizer(gs)
        v.Add(self.head_box, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM, 8)
        v.Add(_gray(wx.StaticText(sc, label='「プロファイルに書く」を外したキーはファイルに書かず、コードの既定 (下の既定値) で動きます。')), 0, wx.LEFT | wx.BOTTOM, 8)
        # 0.1.5: 見出しごとにまとめて並べ、上の「移動」で見出しへ飛ぶ (項目が増えて長くなったため)
        jump = wx.BoxSizer(wx.HORIZONTAL)
        jump.Add(wx.StaticText(sc, label='移動:'), 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 6)
        self.ch_jump = wx.Choice(sc, choices=[g[0] for g in SETTING_GROUPS] + ['その他'])
        jump.Add(self.ch_jump, 0)
        v.Add(jump, 0, wx.LEFT | wx.BOTTOM, 8)
        self.ch_jump.Bind(wx.EVT_CHOICE, self.on_jump)
        self.group_heads = {}
        specs = sorted(SETTING_SPECS, key=lambda s: setting_group_index(s['key']))   # sorted は安定 (同じ見出しの中は元の順)
        last_group = None
        for spec in specs:
            gi = setting_group_index(spec['key'])
            if gi != last_group:
                last_group = gi
                title = SETTING_GROUPS[gi][0] if gi < len(SETTING_GROUPS) else 'その他'
                head = _bold(wx.StaticText(sc, label='■ ' + title))
                self.group_heads[gi] = head
                v.Add(head, 0, wx.LEFT | wx.TOP | wx.BOTTOM, 8)
            row = ParamRow(sc, spec, self.on_row_change)
            self.rows.append(row)
            v.Add(row, 0, wx.EXPAND | wx.LEFT | wx.RIGHT, 8)
            v.Add(wx.StaticLine(sc), 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.TOP, 8)
        # 0.1.16: HUD の上下 (hud.position の adjust)。基本は 窓の中心 → 板の中心 の軸。軸を上下に動かす (RECENTER は使わない)
        v.Add(_bold(wx.StaticText(sc, label='■ HUD の上下 (hud.position)')), 0, wx.LEFT | wx.TOP | wx.BOTTOM, 8)
        v.Add(_gray(wx.StaticText(sc, label='HUD の軸 (基準の目 → 窓の中心 → 板の中心) を上下に動かします。+ で上。コクピットの POSITION ▸ HUD ▸ HUD UP / DOWN と同じ値です。\n'
                                            '頭に合わせる RECENTER は使いません (手で合わせる)。変えるとコクピットへその場で送ります (保存は保存ボタン)。')), 0, wx.LEFT | wx.BOTTOM, 8)
        ph = wx.BoxSizer(wx.HORIZONTAL)
        ph.Add(wx.StaticText(sc, label='中心:'), 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 6)
        self.pos_center = wx.Choice(sc, choices=['eye (目の高さ)', 'low (下げる)'])
        ph.Add(self.pos_center, 0, wx.RIGHT, 12)
        ph.Add(wx.StaticText(sc, label='上下 [m]:'), 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 6)
        self.pos_up = wx.SpinCtrlDouble(sc, min=-0.3, max=0.3, initial=0.0, inc=0.001, size=(120, -1))
        self.pos_up.SetDigits(3)
        ph.Add(self.pos_up, 0, wx.RIGHT, 12)
        self.pos_reset = wx.Button(sc, label='リセット (0 に戻す)')
        ph.Add(self.pos_reset, 0)
        v.Add(ph, 0, wx.LEFT | wx.BOTTOM, 8)
        self.pos_loading = False
        self.pos_center.Bind(wx.EVT_CHOICE, lambda e: self.on_pos(False))
        self.pos_up.Bind(wx.EVT_SPINCTRLDOUBLE, lambda e: self.on_pos(False))
        self.pos_reset.Bind(wx.EVT_BUTTON, lambda e: self.on_pos(True))
        # 0.1.15: HUD の通知の段 (hud.indicators)
        v.Add(_bold(wx.StaticText(sc, label='■ HUD の通知の段 (hud.indicators)')), 0, wx.LEFT | wx.TOP | wx.BOTTOM, 8)
        v.Add(_gray(wx.StaticText(sc, label='右の列の CRUISE の下に、上から並べた順に出します (緑の枠つき。{} 個まで。デバッグの段はその下)。\n'
                                            '見張る vJoy のボタンが出たら光ります (パネルでもパッドでも)。パネルの項目の「HUD の印」に名前を選んでも光ります。\n'
                                            'ゲームの状態は読めないので、操作をしたという印です。'.format(IND_SLOTS))), 0, wx.LEFT | wx.BOTTOM, 8)
        self.ind_lst = wx.ListCtrl(sc, style=wx.LC_REPORT | wx.LC_SINGLE_SEL, size=(-1, 150))
        for i, (t, w) in enumerate((('段', 50), ('名前 (label)', 200), ('vJoy ボタン', 140), ('出し方', 90), ('残す秒数', 90), ('id', 120))):
            self.ind_lst.InsertColumn(i, t, width=w)
        v.Add(self.ind_lst, 0, wx.EXPAND | wx.LEFT | wx.RIGHT, 8)
        ih = wx.BoxSizer(wx.HORIZONTAL)
        self.ind_btns = {}
        for key, label in (('add', '足す…'), ('edit', '直す…'), ('del', '消す'), ('up', '上へ'), ('down', '下へ')):
            b = wx.Button(sc, label=label)
            b.Bind(wx.EVT_BUTTON, lambda e, k=key: self.on_ind(k))
            ih.Add(b, 0, wx.RIGHT, 6)
            self.ind_btns[key] = b
        v.Add(ih, 0, wx.ALL, 8)
        self.ind_lst.Bind(wx.EVT_LIST_ITEM_ACTIVATED, lambda e: self.on_ind('edit'))
        v.Add(_bold(wx.StaticText(sc, label='その他の設定 (読むだけ。そのまま保存されます)')), 0, wx.ALL, 8)
        self.extra = wx.TextCtrl(sc, style=wx.TE_MULTILINE | wx.TE_READONLY | wx.TE_DONTWRAP, size=(-1, 120))
        v.Add(self.extra, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 8)
        sc.SetSizer(v)
        outer = wx.BoxSizer(wx.VERTICAL)
        outer.Add(sc, 1, wx.EXPAND)
        self.SetSizer(outer)
        self.sc = sc

    def on_jump(self, event):
        """0.1.5: 選んだ見出しまで巻き戻す。"""
        head = self.group_heads.get(self.ch_jump.GetSelection())
        if head is None:
            return
        try:
            y = self.sc.CalcUnscrolledPosition(head.GetPosition())[1]
            self.sc.Scroll(0, max(0, y // 12))
        except Exception as e:
            self.frame.set_status('見出しへ移動できません: {}'.format(e))

    def on_model_loaded(self):
        settings = self.model.settings()
        prof = self.model.data.get('profile')
        name = prof.get('name') if isinstance(prof, dict) else None
        self.name_st.SetLabel('プロファイル: {}'.format(name or os.path.basename(self.model.path or '')))
        self.loading_head = True
        try:
            head_ok = prof is None or isinstance(prof, dict)
            for key, c in self.head_ctrls.items():
                val = prof.get(key) if isinstance(prof, dict) else None
                c.ChangeValue('' if val is None else str(val))
                c.Enable(head_ok)
        finally:
            self.loading_head = False
        usable = settings is not None or self.model.data.get('settings') is None
        for row in self.rows:
            key = row.spec['key']
            present = bool(settings) and key in settings
            row.load(present, settings[key] if present else None)
            row.set_active(usable)
        extra_lines = []
        if settings:
            for k in settings:
                if k not in SETTING_KEYS and k not in (IND_KEY, 'hud.position'):   # 0.1.15 / 0.1.16: 上の一覧と HUD の上下で
                    extra_lines.append('{} = {}'.format(k, json.dumps(settings[k], ensure_ascii=False)))
        if not usable:
            extra_lines.append('settings が { } の形ではないので、ここでは編集できません')
        self.extra.SetValue('\n'.join(extra_lines) if extra_lines else '(なし)')
        self._ind_fill()
        self._pos_fill()
        for b in self.ind_btns.values():
            b.Enable(usable)
        self.sc.Layout()
        self.sc.FitInside()

    def _pos_state(self):
        """0.1.16: settings の hud.position (無ければ既定の形)。"""
        st = (self.model.settings() or {}).get('hud.position')
        st = dict(st) if isinstance(st, dict) else {}
        adj = st.get('adjust') if isinstance(st.get('adjust'), dict) else {}
        adj = dict((k, list(adj[k]) if isinstance(adj.get(k), list) and len(adj[k]) == 2 else [0.0, 0.0]) for k in ('low', 'eye'))
        st['adjust'] = adj
        if st.get('center') not in ('eye', 'low'):
            st['center'] = 'eye'
        return st

    def _pos_fill(self):
        self.pos_loading = True
        try:
            st = self._pos_state()
            self.pos_center.SetSelection(0 if st['center'] == 'eye' else 1)
            try:
                self.pos_up.SetValue(float(st['adjust'][st['center']][1]))
            except (TypeError, ValueError):
                self.pos_up.SetValue(0.0)
        finally:
            self.pos_loading = False

    def on_pos(self, reset):
        """0.1.16: HUD の上下を settings の hud.position に書き、コクピットへその場で送る。リセット = 今の中心の上下を 0 に。"""
        if self.pos_loading:
            return
        settings = self.model.settings(create=True)
        if settings is None:
            return
        st = self._pos_state()
        center = 'eye' if self.pos_center.GetSelection() <= 0 else 'low'
        if center != st['center'] and not reset:
            st['center'] = center                    # 中心を変えたら、その中心の上下を見せる (値は変えない)
            settings['hud.position'] = st
            self._pos_fill()
        else:
            up = 0.0 if reset else round(float(self.pos_up.GetValue()), 4)
            st['adjust'][center][1] = up
            st['center'] = center
            if reset:
                st['adjust'][center][0] = 0.0
            settings['hud.position'] = st
            if reset:
                self._pos_fill()
        self.frame.mark_dirty()
        self.frame.send_setting_live('hud.position', settings['hud.position'], False)

    def _ind_fill(self, select=None):
        """0.1.15: 通知の段の一覧を作り直す。"""
        self.ind_lst.DeleteAllItems()
        for i, d in enumerate(indicator_list(self.model.data)):
            btn, mode, sec = indicator_text(d)
            n = self.ind_lst.InsertItem(i, str(i + 1) if i < IND_SLOTS else '(出ない)')
            for col, val in ((1, str(d.get('label', ''))), (2, btn), (3, mode), (4, sec), (5, str(d.get('id', '')))):
                self.ind_lst.SetItem(n, col, val)
        if select is not None and 0 <= select < self.ind_lst.GetItemCount():
            self.ind_lst.Select(select)
            self.ind_lst.EnsureVisible(select)

    def on_ind(self, what):
        """0.1.15: 通知の段の 足す / 直す / 消す / 上へ / 下へ。settings の hud.indicators を書き換えて、コクピットへその場で送る。"""
        settings = self.model.settings(create=True)
        if settings is None:
            return
        raw = settings.get(IND_KEY)
        lst = list(raw) if isinstance(raw, list) else []
        i = self.ind_lst.GetFirstSelected()
        sel = None
        if what in ('edit', 'del', 'up', 'down') and not (0 <= i < len(lst)):
            self.frame.set_status('一覧の行を選んでください')
            return
        if what in ('add', 'edit'):
            dlg = IndicatorDialog(self, lst[i] if what == 'edit' and isinstance(lst[i], dict) else None)
            try:
                if dlg.ShowModal() != wx.ID_OK:
                    return
                d = dlg.get_value()
            finally:
                dlg.Destroy()
            if what == 'add':
                lst.append(d)
                sel = len(lst) - 1
            else:
                lst[i] = d
                sel = i
        elif what == 'del':
            del lst[i]
            sel = min(i, len(lst) - 1)
        elif what == 'up' and i > 0:
            lst[i - 1], lst[i] = lst[i], lst[i - 1]
            sel = i - 1
        elif what == 'down' and i < len(lst) - 1:
            lst[i + 1], lst[i] = lst[i], lst[i + 1]
            sel = i + 1
        else:
            return
        if lst:
            settings[IND_KEY] = lst
        else:
            settings.pop(IND_KEY, None)
        self._ind_fill(sel)
        self.frame.mark_dirty()
        self.frame.send_setting_live(IND_KEY, settings.get(IND_KEY), IND_KEY not in settings)

    def on_head_text(self, event, key):
        event.Skip()
        if self.loading_head:
            return
        data = self.model.data
        prof = data.get('profile')
        text = self.head_ctrls[key].GetValue()
        if prof is None:
            if text == '':
                return
            prof = collections.OrderedDict()
            data['profile'] = prof
        if not isinstance(prof, dict):
            return
        if text == '':
            prof.pop(key, None)     # 空ならキーを書かない (名前は id → ファイル名の順に代わりが使われる)
        else:
            prof[key] = text
        if key == 'name':
            self.name_st.SetLabel('プロファイル: {}'.format(text or os.path.basename(self.model.path or '')))
        self.frame.mark_dirty()

    def on_row_change(self, row):
        key = row.spec['key']
        settings = self.model.settings(create=True)
        if settings is None:
            return
        on = row.chk.GetValue()
        if on and key in settings and _same_setting_value(settings[key], row.get_value()):
            return      # 0.1.14: 値が変わっていない (読み込みのときの wx のイベントが後から届いたもの)。送らない (#159、コクピットが重くなる)
        if not on and key not in settings:
            return
        if on:
            settings[key] = row.get_value()
        elif key in settings:
            del settings[key]
        self.frame.mark_dirty()
        self.frame.send_setting_live(key, settings.get(key), not row.chk.GetValue())   # 0.1.12: その場でコクピットへ


def _same_setting_value(a, b):
    """0.1.14: 設定の値が同じか。数は小数 4 桁の差まで同じとみなす (送るときに丸めるため、#159)。"""
    if isinstance(a, bool) or isinstance(b, bool):
        return a is b or a == b
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return abs(float(a) - float(b)) < 5e-5
    return a == b


# ------------------------------------------------------------------------------
# パネルの見本 (丸いメニュー)
# ------------------------------------------------------------------------------
class PreviewPanel(wx.Panel):
    COLORS = {
        'item': (70, 110, 170), 'folder': (60, 140, 140), 'none': (95, 95, 95), 'rest': (120, 120, 120),
        'missing': (200, 40, 190), 'back': (70, 140, 80),
    }

    def __init__(self, parent):
        self.entries = []
        self.caption = ''
        self.highlight = None       # 光らせるスロットの添字 (0 始まり。無ければ None)
        self.font_text = None       # 描くときに作る (ふつうの字の字体 / 印の字体)
        self.font_pad = None
        # wx 4.0 では、最初に描く前に BG_STYLE_PAINT を決めておく (作る前に決めて、作る)
        wx.Panel.__init__(self)
        try:
            self.SetBackgroundStyle(wx.BG_STYLE_PAINT)
        except Exception:
            pass
        self.Create(parent, size=(PREVIEW_SIZE, PREVIEW_SIZE))
        try:
            self.SetBackgroundStyle(wx.BG_STYLE_PAINT)
        except Exception:
            pass
        self.SetMinSize((PREVIEW_SIZE, PREVIEW_SIZE))
        self.Bind(wx.EVT_PAINT, self.on_paint)
        self.Bind(wx.EVT_ERASE_BACKGROUND, lambda e: None)
        self.Bind(wx.EVT_SIZE, self.on_size)

    def on_size(self, event):
        self.Refresh()
        event.Skip()

    def set_level(self, entries, caption='', highlight=None):
        self.entries = entries
        self.caption = caption
        self.highlight = highlight
        self.Refresh()

    def on_paint(self, event):
        pdc = wx.PaintDC(self)          # 必ず作る (作らないと描き直しが続く)
        try:
            w, h = self.GetClientSize()
            if w < 2 or h < 2:
                return                  # 0 x 0 のときは描かない
            bmp = wx.Bitmap(w, h)
            dc = wx.MemoryDC(bmp)
            try:
                dc.SetBackground(wx.Brush(wx.Colour(30, 32, 36)))
                dc.Clear()
                try:
                    self._draw(dc, w, h)
                except Exception as e:
                    dc.SetTextForeground(wx.Colour(235, 235, 235))
                    dc.DrawText('見本を描けません: {}'.format(e), 6, 6)
            finally:
                dc.SelectObject(wx.NullBitmap)
            pdc.DrawBitmap(bmp, 0, 0)
        except Exception:
            pass

    def _draw_parts(self, gc, parts, mx, my):
        """字と印を横に並べて、(mx, my) を中心に描く。印は字体が読めていればその字体、無ければ [A] のような字。"""
        if self.font_text is None:
            self.font_text = wx.Font(8, wx.FONTFAMILY_SWISS, wx.FONTSTYLE_NORMAL, wx.FONTWEIGHT_NORMAL)
            self.font_pad = make_pad_font(9)
        col = wx.Colour(235, 235, 235)
        lines = [[]]                                   # 0.1.14: 改行 (本当の改行か、文字の \n) で行を分ける (3 行まで。コクピットと同じ)
        for kind, val in parts:
            if kind == 'g':
                if self.font_pad is not None and val in GLYPH_CHARS:
                    lines[-1].append((GLYPH_CHARS[val], self.font_pad))
                else:
                    lines[-1].append(('[{}]'.format(val), self.font_text))
            else:
                segs = str(val).replace('\\n', '\n').replace('\\N', '\n').split('\n')
                for j, seg in enumerate(segs):
                    if j > 0:
                        lines.append([])
                    if seg.strip():
                        lines[-1].append((seg.strip() if len(segs) > 1 else seg, self.font_text))
        lines = lines[:3]
        measured = []
        for pieces in lines:
            sizes = []
            for t, f in pieces:
                gc.SetFont(f, col)
                sizes.append(gc.GetTextExtent(t)[:2])
            measured.append((pieces, sizes, max([sz[1] for sz in sizes] + [1])))
        pitch = max(m[2] for m in measured) * 1.05
        for k, (pieces, sizes, height) in enumerate(measured):
            ly = my + (k - (len(measured) - 1) / 2.0) * pitch
            x = mx - sum(sz[0] for sz in sizes) / 2.0
            for (t, f), (tw, th) in zip(pieces, sizes):
                gc.SetFont(f, col)
                gc.DrawText(t, x, ly - th / 2.0)
                x += tw
        gc.SetFont(self.font_text, col)

    def _draw(self, dc, w, h):
        import math
        gc = wx.GraphicsContext.Create(dc)
        if gc is None:
            dc.SetTextForeground(wx.Colour(235, 235, 235))
            dc.DrawText(self.caption, 6, 3)
            return
        cx, cy = w / 2.0, h / 2.0 + 6
        big = min(w, h / 1.0) / 2.0 - 14
        small = big * 0.26
        gc.SetFont(wx.Font(8, wx.FONTFAMILY_SWISS, wx.FONTSTYLE_NORMAL, wx.FONTWEIGHT_NORMAL), wx.Colour(235, 235, 235))
        gc.DrawText(self.caption, 6, 3)
        n = len(self.entries)
        if n == 0:
            gc.DrawText('(スロットがありません)', cx - 50, cy)
            return

        def pt(a, r):
            return cx + r * math.sin(a), cy - r * math.cos(a)

        steps = 12
        hl_path = None
        for i, entry in enumerate(self.entries):
            text, kind = entry[0], entry[1]
            a0 = (i - 0.5) * 2 * math.pi / n
            a1 = (i + 0.5) * 2 * math.pi / n
            path = gc.CreatePath()
            x, y = pt(a0, big)
            path.MoveToPoint(x, y)
            for s in range(1, steps + 1):
                x, y = pt(a0 + (a1 - a0) * s / float(steps), big)
                path.AddLineToPoint(x, y)
            for s in range(steps, -1, -1):
                x, y = pt(a0 + (a1 - a0) * s / float(steps), small)
                path.AddLineToPoint(x, y)
            path.CloseSubpath()
            gc.SetBrush(wx.Brush(wx.Colour(*self.COLORS.get(kind, (70, 110, 170)))))
            gc.SetPen(wx.Pen(wx.Colour(20, 20, 24), 2))
            gc.DrawPath(path)
            if i == self.highlight:
                hl_path = path
            parts = entry[2] if len(entry) > 2 else [('t', text)]
            parts = [('t', '{} '.format(i + 1))] + trim_parts(parts, 9)
            mx, my = pt((a0 + a1) / 2.0, (big + small) / 2.0)
            self._draw_parts(gc, parts, mx, my)
        gc.SetBrush(wx.Brush(wx.Colour(30, 32, 36)))
        gc.SetPen(wx.Pen(wx.Colour(20, 20, 24), 2))
        gc.DrawEllipse(cx - small, cy - small, small * 2, small * 2)
        if hl_path is not None:     # 編集中のスロットは、黄色の太い縁で囲む
            gc.SetPen(wx.Pen(wx.Colour(255, 215, 0), 4))
            gc.StrokePath(hl_path)


# ------------------------------------------------------------------------------
# タブ 0: コクピット (動いている本体の操作)
# ------------------------------------------------------------------------------
class CockpitTab(wx.Panel):
    def __init__(self, parent, frame):
        wx.Panel.__init__(self, parent)
        self.frame = frame
        self.shown_profiles = None      # 選び欄に今入れている一覧 (変わったときだけ作り直す)
        self.shown_file = None
        self.ctrls = []                 # 止まっているときに無効にする部品

        self.info = _bold(wx.StaticText(self, label=''))
        self.ch = wx.Choice(self, size=(260, -1))
        self.btn_switch = wx.Button(self, label='切り替え')
        self.btn_reload = wx.Button(self, label='読み直し')
        self.btn_show = wx.Button(self, label='コンソールを出す')
        self.btn_hide = wx.Button(self, label='コンソールを隠す')
        self.dbg_btns = []
        for name, text in DEBUG_COMMANDS:
            b = wx.Button(self, label=text)
            b.dbg_name = name
            self.dbg_btns.append(b)
        self.ctrls = [self.ch, self.btn_switch, self.btn_reload, self.btn_show, self.btn_hide] + self.dbg_btns

        v = wx.BoxSizer(wx.VERTICAL)
        v.Add(self.info, 0, wx.ALL, 10)
        v.Add(_bold(wx.StaticText(self, label='動かしているプロファイル')), 0, wx.LEFT | wx.TOP, 10)
        row = wx.BoxSizer(wx.HORIZONTAL)
        row.Add(self.ch, 0, wx.RIGHT, 6)
        row.Add(self.btn_switch, 0, wx.RIGHT, 6)
        row.Add(self.btn_reload, 0)
        v.Add(row, 0, wx.ALL, 10)
        v.Add(_gray(wx.StaticText(self, label='切り替え = 選んだプロファイルを読み込ませる。読み直し = 今のプロファイルをファイルから読み直させる。')), 0, wx.LEFT, 10)
        v.Add(_bold(wx.StaticText(self, label='黒いコンソール窓')), 0, wx.LEFT | wx.TOP, 18)
        row2 = wx.BoxSizer(wx.HORIZONTAL)
        row2.Add(self.btn_show, 0, wx.RIGHT, 6)
        row2.Add(self.btn_hide, 0)
        v.Add(row2, 0, wx.ALL, 10)
        v.Add(_gray(wx.StaticText(self, label='この窓が開いている間、本体は黒いコンソール窓を隠します。')), 0, wx.LEFT, 10)
        v.Add(_bold(wx.StaticText(self, label='デバッグ (結果は ログ のタブに出ます)')), 0, wx.LEFT | wx.TOP, 18)
        row3 = wx.BoxSizer(wx.HORIZONTAL)
        for b in self.dbg_btns:
            row3.Add(b, 0, wx.RIGHT, 6)
        v.Add(row3, 0, wx.ALL, 10)
        self.SetSizer(v)

        self.btn_switch.Bind(wx.EVT_BUTTON, self.on_switch)
        self.btn_reload.Bind(wx.EVT_BUTTON, lambda e: self.frame.send_cmd({'cmd': 'profile_reload'}))
        self.btn_show.Bind(wx.EVT_BUTTON, lambda e: self.frame.send_cmd({'cmd': 'console', 'show': True}))
        self.btn_hide.Bind(wx.EVT_BUTTON, lambda e: self.frame.send_cmd({'cmd': 'console', 'show': False}))
        for b in self.dbg_btns:
            b.Bind(wx.EVT_BUTTON, self.on_debug)
        self.update_status(None)

    def update_status(self, st):
        """status (動いていれば dict、止まっていれば None) を画面に反映する。1 秒ごとに呼ばれる。"""
        running = st is not None
        for c in self.ctrls:
            try:
                c.Enable(running)
            except Exception:
                pass
        if not running:
            self.info.SetLabel('コクピットは止まっています (ボタンは使えません)')
            return
        self.info.SetLabel(cockpit_summary(st))
        profiles = st.get('profiles')
        profiles = [str(p) for p in profiles] if isinstance(profiles, list) else []
        cur = st.get('profile_file')
        if profiles != self.shown_profiles or cur != self.shown_file:
            # 一覧か今のプロファイルが変わったときだけ選び直す (選んでいる最中の選択を壊さない)
            self.shown_profiles = profiles
            self.shown_file = cur
            self.ch.Clear()
            for p in profiles:
                self.ch.Append(p)
            if cur in profiles:
                self.ch.SetSelection(profiles.index(cur))

    def on_switch(self, event):
        i = self.ch.GetSelection()
        if i == wx.NOT_FOUND:
            self.frame.set_status('切り替えるプロファイルを選んでください')
            return
        self.frame.send_cmd({'cmd': 'profile_load', 'file': self.ch.GetString(i)})

    def on_debug(self, event):
        self.frame.send_cmd({'cmd': 'debug', 'name': event.GetEventObject().dbg_name})


def cockpit_summary(st):
    """状態の 1 行 (窓の上の帯と、コクピットのタブで使う)。st が None なら止まっている。"""
    if st is None:
        return 'コクピット: 止まっている'
    name = st.get('profile_name')
    fname = st.get('profile_file')
    text = 'コクピット: 動作中 v{} / プロファイル: {} ({})'.format(
        st.get('app_version', '?'), name if name else '-', fname if fname else 'ファイルなし')
    if st.get('config_mode'):
        text += ' / コンフィグ中'
    return text


class CloseChoiceDialog(wx.Dialog):
    """閉じるときの 3 択。choice = 'quit' / 'close' / 'cancel'。"""

    def __init__(self, parent):
        wx.Dialog.__init__(self, parent, title='閉じる')
        self.choice = 'cancel'
        v = wx.BoxSizer(wx.VERTICAL)
        v.Add(wx.StaticText(self, label='コクピットが動いています。どうしますか?'), 0, wx.ALL, 14)
        h = wx.BoxSizer(wx.HORIZONTAL)
        for key, text in (('quit', 'コクピットも終了する'), ('close', 'この窓だけ閉じる'), ('cancel', 'キャンセル')):
            b = wx.Button(self, label=text)
            b.choice_key = key
            b.Bind(wx.EVT_BUTTON, self.on_btn)
            h.Add(b, 0, wx.RIGHT, 8)
            if key == 'cancel':
                b.SetDefault()
        v.Add(h, 0, wx.ALL, 14)
        v.Add(_gray(wx.StaticText(self, label='「この窓だけ閉じる」を選ぶと、本体は黒いコンソール窓をまた出します。')), 0, wx.LEFT | wx.RIGHT | wx.BOTTOM, 14)
        self.SetSizerAndFit(v)
        self.CentreOnParent()

    def on_btn(self, event):
        self.choice = event.GetEventObject().choice_key
        self.EndModal(wx.ID_OK if self.choice != 'cancel' else wx.ID_CANCEL)


def ask_close_choice(parent):
    dlg = CloseChoiceDialog(parent)
    try:
        dlg.ShowModal()
        return dlg.choice       # X で閉じたときは 'cancel' のまま
    finally:
        dlg.Destroy()


# ------------------------------------------------------------------------------
# 印の一覧 (ラベルの「印…」で出る小さな窓)
# ------------------------------------------------------------------------------
class GlyphPopup(wx.PopupTransientWindow):
    """13 個の印をボタンで並べる。押すと on_pick(名前) を呼んで閉じる。
    印の字体が読めていれば本物の印、読めなければ名前をボタンに出す。外を押しても閉じる。"""

    def __init__(self, parent, on_pick):
        wx.PopupTransientWindow.__init__(self, parent, wx.SIMPLE_BORDER)
        self.on_pick = on_pick
        panel = wx.Panel(self)
        pad = make_pad_font(16)
        grid = wx.GridSizer(0, 5, 4, 4)
        for name in GLYPH_NAMES:
            cell = wx.BoxSizer(wx.VERTICAL)
            if pad is not None:
                b = wx.Button(panel, label=GLYPH_CHARS[name], size=(48, 42))
                b.SetFont(pad)
            else:
                b = wx.Button(panel, label=name, size=(56, 34))
            b.SetToolTip('{' + name + '}')
            b.Bind(wx.EVT_BUTTON, lambda e, n=name: self._pick(n))
            cell.Add(b, 0, wx.ALIGN_CENTER)
            if pad is not None:
                cell.Add(_gray(wx.StaticText(panel, label=name)), 0, wx.ALIGN_CENTER)
            grid.Add(cell, 0, wx.ALIGN_CENTER)
        outer = wx.BoxSizer(wx.VERTICAL)
        outer.Add(grid, 0, wx.ALL, 6)
        panel.SetSizerAndFit(outer)
        self.SetClientSize(panel.GetSize())

    def _pick(self, name):
        self.Dismiss()
        wx.CallAfter(self.on_pick, name)        # 閉じ終わってから入れる (入れる側が字の欄に戻るため)


# ------------------------------------------------------------------------------
# タブ 4: ボタン (input)
# ------------------------------------------------------------------------------
BIND_MODES = [('default', '既定のまま'), ('none', '出さない'), ('button', 'vJoy ボタン'), ('axis', 'vJoy 軸'),
              ('panel_left', '左パネルを実行'), ('panel_right', '右パネルを実行')]
BIND_MODE_ZONE = ('zone', '区画ボタン (5 つの番号を決める)')


class IndicatorDialog(wx.Dialog):
    """0.1.15: 通知の段 1 つ (hud.indicators の 1 行) の編集。"""

    def __init__(self, parent, d):
        wx.Dialog.__init__(self, parent, title='HUD の通知の段')
        d = d or {}
        self.orig = d
        v = wx.BoxSizer(wx.VERTICAL)
        grid = wx.FlexGridSizer(5, 2, 6, 8)
        self.txt_label = wx.TextCtrl(self, size=(220, -1), value=str(d.get('label', '')))
        btns = d.get('buttons')
        if isinstance(btns, int):
            btns = [btns]
        self.txt_btns = wx.TextCtrl(self, size=(220, -1), value=', '.join(str(b) for b in btns) if isinstance(btns, list) else '')
        self.ch_mode = wx.Choice(self, choices=IND_MODE_TEXT)
        self.ch_mode.SetSelection(IND_MODES.index(d.get('mode')) if d.get('mode') in IND_MODES else 0)
        self.spin_sec = wx.SpinCtrlDouble(self, min=0.0, max=60.0, inc=0.5, initial=float(d.get('sec', IND_SEC_DEFAULT)) if _is_num(d.get('sec', IND_SEC_DEFAULT)) else IND_SEC_DEFAULT, size=(100, -1))
        self.spin_sec.SetDigits(1)
        self.txt_id = wx.TextCtrl(self, size=(220, -1), value=str(d.get('id', '')))
        for title, ctrl in (('名前 (HUD に出す文字。英大文字・数字)', self.txt_label),
                            ('見張る vJoy ボタン (カンマ区切り。空でもよい)', self.txt_btns),
                            ('出し方', self.ch_mode),
                            ('残す秒数 (pulse のとき)', self.spin_sec),
                            ('id (空なら名前。パネルの hud で使う)', self.txt_id)):
            grid.Add(wx.StaticText(self, label=title), 0, wx.ALIGN_CENTER_VERTICAL)
            grid.Add(ctrl, 0)
        v.Add(grid, 0, wx.ALL, 8)
        v.Add(_gray(wx.StaticText(self, label='例: GEAR = ボタン 9、pulse 2 秒 / FLARE = 22、pulse 1 秒 / AUTO PILOT = 21、toggle')), 0, wx.LEFT | wx.RIGHT, 8)
        v.Add(self.CreateStdDialogButtonSizer(wx.OK | wx.CANCEL), 0, wx.ALL | wx.ALIGN_RIGHT, 8)
        self.SetSizerAndFit(v)
        self.ch_mode.Bind(wx.EVT_CHOICE, lambda e: self.spin_sec.Enable(self.ch_mode.GetSelection() == 0))
        self.spin_sec.Enable(self.ch_mode.GetSelection() == 0)
        self.Bind(wx.EVT_BUTTON, self.on_ok, id=wx.ID_OK)

    def get_value(self):
        """形を調べて dict を返す (元の行の知らないキーは残す)。悪ければ ValueError。"""
        label = self.txt_label.GetValue().strip().upper()
        if not label:
            raise ValueError('名前を書いてください')
        bad = sorted(set(c for c in label if c not in LABEL_OK_CHARS))
        if bad:
            raise ValueError('名前に HUD の文字で出せない字があります: {} (A-Z 0-9 空白 / . - + だけ)'.format(' '.join(bad)))
        text = self.txt_btns.GetValue().replace('、', ',').strip()
        btns = []
        if text:
            for t in text.split(','):
                t = t.strip()
                if not t:
                    continue
                if not t.isdigit() or not (1 <= int(t) <= 128):
                    raise ValueError('ボタンは 1〜128 の整数をカンマで区切ってください ({})'.format(t))
                btns.append(int(t))
        d = collections.OrderedDict()
        d['label'] = label
        idv = self.txt_id.GetValue().strip()
        if idv:
            d['id'] = idv
        if btns:
            d['buttons'] = btns
        mode = IND_MODES[max(0, self.ch_mode.GetSelection())]
        d['mode'] = mode
        if mode == 'pulse':
            d['sec'] = round(float(self.spin_sec.GetValue()), 2)
        for k, val in self.orig.items():
            if k not in ('label', 'id', 'buttons', 'mode', 'sec'):
                d[k] = val
        return d

    def on_ok(self, event):
        try:
            self.get_value()
        except ValueError as e:
            wx.MessageBox(str(e), '入力を直してください', wx.OK | wx.ICON_WARNING)
            return
        event.Skip()


class BindingDialog(wx.Dialog):
    """表の入力 1 つの出力を選ぶ。OK を押したときに形を調べ、get_choice() で選びを返す。"""

    def __init__(self, parent, label, key, state):
        wx.Dialog.__init__(self, parent, title='割り当てを変える: {}'.format(label.split('  (')[0]))
        self.key = key
        self.modes = list(BIND_MODES) + ([BIND_MODE_ZONE] if key.endswith('.stick_click') else [])
        v = wx.BoxSizer(wx.VERTICAL)
        v.Add(_gray(wx.StaticText(self, label='今の出力: {}'.format(state['text']))), 0, wx.ALL, 8)
        if state['mode'] == 'custom':
            v.Add(wx.StaticText(self, label='今は複数か特殊な割り当てです。ここで選ぶと、この入力の割り当てを置き換えます。\n(細かい指定は下の「そのほかの割り当て」でも書けます)'), 0, wx.LEFT | wx.RIGHT | wx.BOTTOM, 8)
        self.ch_mode = wx.Choice(self, choices=[t for _, t in self.modes])
        v.Add(self.ch_mode, 0, wx.LEFT | wx.RIGHT, 8)
        self.spin = wx.SpinCtrl(self, min=1, max=128, initial=1, size=(100, -1))
        self.ch_axis = wx.Choice(self, choices=VJOY_AXES)
        self.ch_axis.SetSelection(0)
        self.txt_zone = wx.TextCtrl(self, size=(220, -1))
        lo, hi = ZONE_DEFAULT_RANGE.get(key.split('.')[0], (4, 8))
        self.txt_zone.ChangeValue(','.join(str(n) for n in range(lo, hi + 1)))
        grid = wx.FlexGridSizer(3, 2, 6, 8)
        for title, ctrl in (('ボタン番号 (1〜128)', self.spin), ('軸', self.ch_axis), ('区画の 5 つの番号 (上, 右, 下, 左, 中央の順)', self.txt_zone)):
            grid.Add(wx.StaticText(self, label=title), 0, wx.ALIGN_CENTER_VERTICAL)
            grid.Add(ctrl, 0)
        v.Add(grid, 0, wx.ALL, 8)
        v.Add(_gray(wx.StaticText(self, label='「出さない」「ボタン」「軸」などは、既定の割り当てを外して (unbind) 置き換えます。')), 0, wx.LEFT | wx.RIGHT, 8)
        v.Add(self.CreateStdDialogButtonSizer(wx.OK | wx.CANCEL), 0, wx.ALL | wx.ALIGN_RIGHT, 8)
        self.SetSizerAndFit(v)
        mode = state['mode']
        if mode == 'panel':
            mode = 'panel_left' if state['panel'] == 'left_game' else 'panel_right'
        names = [m for m, _ in self.modes]
        self.ch_mode.SetSelection(names.index(mode) if mode in names else 0)
        if state['button'] is not None and 1 <= state['button'] <= 128:
            self.spin.SetValue(state['button'])
        if state['axis'] in VJOY_AXES:
            self.ch_axis.SetSelection(VJOY_AXES.index(state['axis']))
        if state['buttons']:
            self.txt_zone.ChangeValue(','.join(str(n) for n in state['buttons']))
        self.ch_mode.Bind(wx.EVT_CHOICE, lambda e: self._refresh())
        self.Bind(wx.EVT_BUTTON, self.on_ok, id=wx.ID_OK)
        self._refresh()

    def _refresh(self):
        mode = self.modes[self.ch_mode.GetSelection()][0]
        self.spin.Enable(mode == 'button')
        self.ch_axis.Enable(mode == 'axis')
        self.txt_zone.Enable(mode == 'zone')

    def get_choice(self):
        """選びを dict で返す。区画の番号が悪ければ ValueError。"""
        mode = self.modes[self.ch_mode.GetSelection()][0]
        c = {'mode': mode}
        if mode == 'button':
            c['button'] = int(self.spin.GetValue())
        elif mode == 'axis':
            c['axis'] = VJOY_AXES[max(0, self.ch_axis.GetSelection())]
        elif mode in ('panel_left', 'panel_right'):
            c['mode'] = 'panel'
            c['panel'] = 'left_game' if mode == 'panel_left' else 'right_game'
        elif mode == 'zone':
            c['buttons'] = parse_intlistn(self.txt_zone.GetValue(), 5)
        return c

    def on_ok(self, event):
        try:
            self.get_choice()
        except Exception:
            wx.MessageBox('区画の番号は 1〜128 の整数を 5 つ、カンマで区切ってください', '入力を直してください', wx.OK | wx.ICON_WARNING)
            return
        event.Skip()


class RawBindingDialog(wx.Dialog):
    """そのほかの割り当て 1 行 (input / command / args) の編集。OK で調べる: 知らない入力名は聞く、知らない命令と壊れた JSON は止める。"""

    def __init__(self, parent, row=None):
        wx.Dialog.__init__(self, parent, title='割り当ての行')
        row = row if isinstance(row, dict) else {}
        self.result = None
        cmd = str(row.get('command', BIND_COMMANDS[0]))
        cmds = list(BIND_COMMANDS) + ([cmd] if cmd not in BIND_COMMANDS else [])
        self.cb_input = wx.ComboBox(self, value=str(row.get('input', '')), choices=known_input_names(), size=(260, -1))
        self.ch_cmd = wx.Choice(self, choices=cmds)
        self.ch_cmd.SetSelection(cmds.index(cmd))
        args = row.get('args')
        self.txt_args = wx.TextCtrl(self, style=wx.TE_MULTILINE, size=(380, 110),
                                    value=json.dumps(args, ensure_ascii=False) if isinstance(args, dict) and args else '')
        grid = wx.FlexGridSizer(3, 2, 6, 8)
        for title, ctrl in (('入力 (input)', self.cb_input), ('命令 (command)', self.ch_cmd), ('args (JSON の { })', self.txt_args)):
            grid.Add(wx.StaticText(self, label=title), 0, wx.ALIGN_TOP | wx.TOP, 4)
            grid.Add(ctrl, 0)
        v = wx.BoxSizer(wx.VERTICAL)
        v.Add(grid, 0, wx.ALL, 8)
        v.Add(_gray(wx.StaticText(self, label='例: {"button": 5} / {"axis": "HID_USAGE_SL1"} / {"panel": "left_game"}')), 0, wx.LEFT | wx.RIGHT, 8)
        v.Add(self.CreateStdDialogButtonSizer(wx.OK | wx.CANCEL), 0, wx.ALL | wx.ALIGN_RIGHT, 8)
        self.SetSizerAndFit(v)
        self.Bind(wx.EVT_BUTTON, self.on_ok, id=wx.ID_OK)

    def on_ok(self, event):
        name = self.cb_input.GetValue().strip()
        command = self.ch_cmd.GetString(self.ch_cmd.GetSelection())
        errors, warnings, args = validate_binding_row(name, command, self.txt_args.GetValue())
        if errors:
            wx.MessageBox('\n'.join(errors), '入力を直してください', wx.OK | wx.ICON_WARNING)
            return
        if warnings and wx.MessageBox('\n'.join(warnings) + '\n\nこのまま使いますか?', '確認', wx.YES_NO | wx.ICON_QUESTION) != wx.YES:
            return
        row = collections.OrderedDict()
        row['input'] = name
        row['command'] = command
        row['args'] = args
        self.result = row
        event.Skip()


class ButtonTab(wx.Panel):
    """プロファイルの "input" を編集する。表 = 物理の入力ごとの出力 / 下の一覧 = そのほかの割り当ての行。
    書き換えは apply_binding_choice などの関数で行い、保存は上のバー (プロファイルとパネルのタブと同じ) で行う。"""

    def __init__(self, parent, frame):
        wx.Panel.__init__(self, parent)
        self.frame = frame
        self.model = frame.model
        self.loading = False
        self.other_index = []       # 下の一覧の行 -> bindings の中の番号
        sc = wx.ScrolledWindow(self)
        sc.SetScrollRate(0, 12)
        v = wx.BoxSizer(wx.VERTICAL)
        v.Add(_bold(wx.StaticText(sc, label='ボタンの割り当て (profile の input)')), 0, wx.ALL, 8)
        v.Add(_gray(wx.StaticText(sc, label='B / Y の番号はコントローラーで違うことがあります。コンフィグの LOG ▸ BTN LOG で確かめてください。')), 0, wx.LEFT | wx.BOTTOM, 8)
        self.ch_base = wx.Choice(sc, choices=['default  (コードの既定の割り当てから始める)', 'none  (何も割り当てない状態から始める)'])
        bh = wx.BoxSizer(wx.HORIZONTAL)
        bh.Add(wx.StaticText(sc, label='土台 (input.base):'), 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 6)
        bh.Add(self.ch_base, 0, wx.RIGHT, 10)
        self.base_st = _gray(wx.StaticText(sc, label=''))
        bh.Add(self.base_st, 0, wx.ALIGN_CENTER_VERTICAL)
        v.Add(bh, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM, 8)
        self.lst = wx.ListCtrl(sc, style=wx.LC_REPORT | wx.LC_SINGLE_SEL, size=(-1, 390))
        self.lst.InsertColumn(0, '入力', width=330)
        self.lst.InsertColumn(1, '今の出力', width=460)
        self.lst.InsertColumn(2, '変更', width=90)
        v.Add(self.lst, 0, wx.EXPAND | wx.LEFT | wx.RIGHT, 8)
        self.btn_edit = wx.Button(sc, label='選んだ入力を変える…')
        v.Add(self.btn_edit, 0, wx.ALL, 8)
        v.Add(_gray(wx.StaticText(sc, label='「出さない」「ボタン」などで置き換えると、既定の割り当てを外して (input.unbind) 自分の割り当て (input.bindings) を足します。\n'
                                            '「既定のまま」に戻すと、その入力の unbind と bindings を消します。')), 0, wx.LEFT | wx.BOTTOM, 8)
        v.Add(_bold(wx.StaticText(sc, label='そのほかの割り当て (表にない入力や、表で決められない行)')), 0, wx.ALL, 8)
        self.lst_other = wx.ListCtrl(sc, style=wx.LC_REPORT | wx.LC_SINGLE_SEL, size=(-1, 160))
        self.lst_other.InsertColumn(0, '入力', width=200)
        self.lst_other.InsertColumn(1, '命令', width=150)
        self.lst_other.InsertColumn(2, 'args', width=500)
        v.Add(self.lst_other, 0, wx.EXPAND | wx.LEFT | wx.RIGHT, 8)
        oh = wx.BoxSizer(wx.HORIZONTAL)
        self.btn_add = wx.Button(sc, label='足す…')
        self.btn_oedit = wx.Button(sc, label='直す…')
        self.btn_odel = wx.Button(sc, label='消す')
        for b in (self.btn_add, self.btn_oedit, self.btn_odel):
            oh.Add(b, 0, wx.RIGHT, 6)
        v.Add(oh, 0, wx.ALL, 8)
        self.warn_st = wx.StaticText(sc, label='')
        self.warn_st.SetForegroundColour(wx.Colour(*ORANGE))
        v.Add(self.warn_st, 0, wx.LEFT | wx.BOTTOM, 8)
        sc.SetSizer(v)
        outer = wx.BoxSizer(wx.VERTICAL)
        outer.Add(sc, 1, wx.EXPAND)
        self.SetSizer(outer)
        self.sc = sc
        self.ch_base.Bind(wx.EVT_CHOICE, self.on_base)
        self.btn_edit.Bind(wx.EVT_BUTTON, self.on_edit_row)
        self.lst.Bind(wx.EVT_LIST_ITEM_ACTIVATED, self.on_edit_row)
        self.btn_add.Bind(wx.EVT_BUTTON, lambda e: self.on_other_edit(True))
        self.btn_oedit.Bind(wx.EVT_BUTTON, lambda e: self.on_other_edit(False))
        self.lst_other.Bind(wx.EVT_LIST_ITEM_ACTIVATED, lambda e: self.on_other_edit(False))
        self.btn_odel.Bind(wx.EVT_BUTTON, self.on_other_delete)

    def on_model_loaded(self):
        self.refresh()

    def refresh(self):
        """表と一覧を、今のプロファイルから作り直す (settings の trigger_button_from が変わっていることもあるので、タブを開くたびに呼ぶ)。"""
        data = self.model.data
        inp = data.get('input')
        usable = inp is None or isinstance(inp, dict)
        sel = self.lst.GetFirstSelected()
        sel_o = self.lst_other.GetFirstSelected()
        self.loading = True
        try:
            self.ch_base.SetSelection(1 if _input_base(data) == 'none' else 0)
            raw_base = inp.get('base') if isinstance(inp, dict) else None
            self.base_st.SetLabel("base = {!r} は知らない値です (default として動きます)".format(raw_base)
                                  if raw_base is not None and raw_base not in INPUT_BASES else
                                  ('トリガーのボタンの出し方: {}'.format(_button_from(data))))
            self.ch_base.Enable(usable)
            self.btn_edit.Enable(usable)
            self.btn_add.Enable(usable)
            self.lst.Freeze()
            try:
                self.lst.DeleteAllItems()
                for i, (key, label) in enumerate(BIND_TABLE_ROWS):
                    st = read_binding_state(data, key) if usable else {'text': '(input が { } の形ではありません)', 'changed': False}
                    self.lst.InsertItem(i, label)
                    self.lst.SetItem(i, 1, st['text'])
                    self.lst.SetItem(i, 2, '変更あり' if st['changed'] else '既定')
            finally:
                self.lst.Thaw()
            if 0 <= sel < len(BIND_TABLE_ROWS):
                self.lst.Select(sel)
            self.lst_other.Freeze()
            try:
                self.lst_other.DeleteAllItems()
                self.other_index = []
                for n, (idx, row) in enumerate(other_binding_rows(data) if usable else []):
                    self.other_index.append(idx)
                    if isinstance(row, dict):
                        args = row.get('args')
                        cells = (str(row.get('input', '')), str(row.get('command', '')),
                                 json.dumps(args, ensure_ascii=False) if args is not None else '')
                    else:
                        cells = ('?', '', '{ } の形ではない行: {}'.format(json.dumps(row, ensure_ascii=False)))
                    self.lst_other.InsertItem(n, cells[0])
                    self.lst_other.SetItem(n, 1, cells[1])
                    self.lst_other.SetItem(n, 2, cells[2])
            finally:
                self.lst_other.Thaw()
            if 0 <= sel_o < len(self.other_index):
                self.lst_other.Select(sel_o)
            self.warn_st.SetLabel('' if usable else 'input が { } の形ではないので、ここでは編集できません')
        finally:
            self.loading = False
        self.sc.Layout()
        self.sc.FitInside()

    def _changed(self, msg=None):
        self.frame.mark_dirty()
        if msg:
            self.frame.set_status(msg)
        self.refresh()

    def on_base(self, event):
        if self.loading:
            return
        base = INPUT_BASES[max(0, self.ch_base.GetSelection())]
        try:
            set_input_base(self.model.data, base)
        except ValueError as e:
            self.frame.set_status('土台を書けません: {}'.format(e))
            return
        self._changed()

    def on_edit_row(self, event):
        i = self.lst.GetFirstSelected()
        if i < 0 or i >= len(BIND_TABLE_ROWS):
            self.frame.set_status('先に表の行を選んでください')
            return
        key, label = BIND_TABLE_ROWS[i]
        state = read_binding_state(self.model.data, key)
        dlg = BindingDialog(self, label, key, state)
        try:
            if dlg.ShowModal() != wx.ID_OK:
                return
            choice = dlg.get_choice()
        finally:
            dlg.Destroy()
        try:
            apply_binding_choice(self.model.data, key, choice)
        except Exception as e:
            self.frame.set_status('割り当てを書けません: {}'.format(e))
            return
        self._changed('{} を変えました (保存は上の「保存」で)'.format(label.split('  (')[0]))

    def on_other_edit(self, is_new):
        pos = -1 if is_new else self.lst_other.GetFirstSelected()
        index = None
        row = None
        if not is_new:
            if pos < 0 or pos >= len(self.other_index):
                self.frame.set_status('先に下の一覧の行を選んでください')
                return
            index = self.other_index[pos]
            row = _list_of(self.model.data.get('input'), 'bindings')[index]
        dlg = RawBindingDialog(self, row)
        try:
            if dlg.ShowModal() != wx.ID_OK or dlg.result is None:
                return
            result = dlg.result
        finally:
            dlg.Destroy()
        try:
            store_other_binding(self.model.data, index, result)
        except Exception as e:
            self.frame.set_status('割り当てを書けません: {}'.format(e))
            return
        self._changed('割り当ての行を{}しました'.format('足' if is_new else '直'))

    def on_other_delete(self, event):
        pos = self.lst_other.GetFirstSelected()
        if pos < 0 or pos >= len(self.other_index):
            self.frame.set_status('先に下の一覧の行を選んでください')
            return
        delete_other_binding(self.model.data, self.other_index[pos])
        self._changed('割り当ての行を消しました')


# ------------------------------------------------------------------------------
# タブ 5: パネル
# ------------------------------------------------------------------------------
KIND_ITEM, KIND_FOLDER, KIND_NONE, KIND_REST, KIND_EMPTY = '項目', 'フォルダ', 'NONE', 'REST', '空'


class PanelTab(wx.Panel):
    def __init__(self, parent, frame):
        wx.Panel.__init__(self, parent)
        self.frame = frame
        self.model = frame.model
        self.cur = None            # 選んでいる木の印 (タプル)
        self.cur_item = None       # 選んでいる項目の dict (空きなら None)
        self.loading = False
        self.rebuilding = False
        self.last_problems = None
        self.node_of = {}
        self.brake_rows = []
        self.left_fname = None     # 左の見本に出している階層 (右を選んでいる間も覚えておく)
        self._build()

    # ---- 画面の組み立て ----
    def _build(self):
        self.tree = wx.TreeCtrl(self, size=(290, -1), style=wx.TR_HAS_BUTTONS | wx.TR_HIDE_ROOT | wx.TR_SINGLE)
        self.btn_add = wx.Button(self, label='スロットを足す')
        self.btn_del = wx.Button(self, label='消す')
        self.btn_folder = wx.Button(self, label='フォルダを足す')
        self.btn_up = wx.Button(self, label='上へ')
        self.btn_down = wx.Button(self, label='下へ')
        grid = wx.FlexGridSizer(3, 2, 4, 4)
        for b in (self.btn_add, self.btn_del, self.btn_folder, self.btn_up, self.btn_down):
            grid.Add(b, 0, wx.EXPAND)
        left = wx.BoxSizer(wx.VERTICAL)
        left.Add(self.tree, 1, wx.EXPAND | wx.BOTTOM, 6)
        left.Add(grid, 0, wx.EXPAND)

        self.form = wx.ScrolledWindow(self)
        self.form.SetScrollRate(0, 12)
        fv = wx.BoxSizer(wx.VERTICAL)
        self.info = _gray(wx.StaticText(self.form, label='左の木からスロットかフォルダを選んでください。'))
        fv.Add(self.info, 0, wx.ALL, 8)
        self.box_folder = self._build_folder_box(self.form)
        fv.Add(self.box_folder, 0, wx.EXPAND | wx.ALL, 4)
        self.box_slot = self._build_slot_box(self.form)
        fv.Add(self.box_slot, 0, wx.EXPAND | wx.ALL, 4)
        self.box_side = self._build_side_box(self.form)
        fv.Add(self.box_side, 0, wx.EXPAND | wx.ALL, 4)
        self.form.SetSizer(fv)

        self.preview_l = PreviewPanel(self)
        self.preview_r = PreviewPanel(self)
        pair = wx.BoxSizer(wx.HORIZONTAL)
        pair.Add(self.preview_l, 0, wx.RIGHT, 6)
        pair.Add(self.preview_r, 0)
        right = wx.BoxSizer(wx.VERTICAL)
        right.Add(pair, 0)
        right.Add(_gray(wx.StaticText(self, label='見本: 左パネル (今の階層) と右パネルを並べて出します。1 番が上、時計回り。\n黄色の縁 = 編集中の項目、灰 = NONE/REST、赤紫 = 書いていない番号、緑 = 戻る')), 0, wx.TOP, 6)

        top = wx.BoxSizer(wx.HORIZONTAL)
        top.Add(left, 0, wx.EXPAND | wx.ALL, 6)
        top.Add(self.form, 1, wx.EXPAND | wx.TOP | wx.BOTTOM, 6)
        top.Add(right, 0, wx.ALL, 6)

        self.val = wx.ListCtrl(self, style=wx.LC_REPORT | wx.LC_SINGLE_SEL, size=(-1, 140))
        self.val.InsertColumn(0, '種類', width=60)
        self.val.InsertColumn(1, '場所', width=170)
        self.val.InsertColumn(2, '内容', width=800)
        v = wx.BoxSizer(wx.VERTICAL)
        v.Add(top, 1, wx.EXPAND)
        v.Add(_bold(wx.StaticText(self, label='警告の一覧 (変えるたびに作り直します)')), 0, wx.LEFT, 8)
        v.Add(self.val, 0, wx.EXPAND | wx.ALL, 6)
        self.SetSizer(v)

        self.tree.Bind(wx.EVT_TREE_SEL_CHANGED, self.on_tree_sel)
        self.Bind(wx.EVT_SHOW, self.on_show_event)
        self.btn_add.Bind(wx.EVT_BUTTON, self.on_add_slot)
        self.btn_del.Bind(wx.EVT_BUTTON, self.on_delete)
        self.btn_folder.Bind(wx.EVT_BUTTON, self.on_add_folder)
        self.btn_up.Bind(wx.EVT_BUTTON, lambda e: self.on_move(-1))
        self.btn_down.Bind(wx.EVT_BUTTON, lambda e: self.on_move(1))

    def on_show_event(self, event):
        event.Skip()
        if event.IsShown():
            self.on_shown()

    def _mk_row(self, parent, text, make_ctrl, expand=False):
        p = wx.Panel(parent)
        s = wx.BoxSizer(wx.HORIZONTAL)
        st = wx.StaticText(p, label=text, size=(120, -1))
        ctrl = make_ctrl(p)
        s.Add(st, 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 6)
        s.Add(ctrl, 1 if expand else 0, wx.ALIGN_CENTER_VERTICAL)
        p.SetSizer(s)
        return p, ctrl

    def _build_folder_box(self, parent):
        p = wx.Panel(parent)
        v = wx.BoxSizer(wx.VERTICAL)
        self.folder_title = _bold(wx.StaticText(p, label=''))
        v.Add(self.folder_title, 0, wx.ALL, 4)
        self.txt_fname = wx.TextCtrl(p, size=(220, -1), style=wx.TE_PROCESS_ENTER)
        self.btn_rename = wx.Button(p, label='名前を変える')
        self.btn_root = wx.Button(p, label='ルートにする')
        r = wx.BoxSizer(wx.HORIZONTAL)
        r.Add(self.txt_fname, 0, wx.RIGHT, 6)
        r.Add(self.btn_rename, 0, wx.RIGHT, 6)
        r.Add(self.btn_root, 0)
        v.Add(r, 0, wx.ALL, 4)
        v.Add(_gray(wx.StaticText(p, label='名前を変えると、指している項目の folder も書き換えます。')), 0, wx.ALL, 4)
        p.SetSizer(v)
        self.btn_rename.Bind(wx.EVT_BUTTON, self.on_rename)
        self.txt_fname.Bind(wx.EVT_TEXT_ENTER, self.on_rename)
        self.btn_root.Bind(wx.EVT_BUTTON, self.on_make_root)
        return p

    def _build_side_box(self, parent):
        """左右のパネル全体の設定 (今は latch だけ)。"""
        p = wx.Panel(parent)
        v = wx.BoxSizer(wx.VERTICAL)
        self.chk_latch = wx.CheckBox(p, label='選びを残す (latch)')
        v.Add(self.chk_latch, 0, wx.ALL, 4)
        v.Add(_gray(wx.StaticText(p, label='チェックあり (既定) = スティックを中央に戻しても、選んだ項目が残る。\n'
                                           '外す = 中央に戻すと選びが消えて、前に選んでいた項目に戻る。項目ごとの latch があれば、そちらが先。')),
              0, wx.LEFT | wx.BOTTOM, 4)
        p.SetSizer(v)
        self.chk_latch.Bind(wx.EVT_CHECKBOX, self.on_side_latch)
        return p

    def on_side_latch(self, event):
        if self.loading or self.cur is None or self.cur[0] != 'side':
            return
        sd = get_side(self.model.data, self.cur[1], create=True)
        if self.chk_latch.GetValue():
            sd.pop('latch', None)       # 既定 (true) に戻す = キーを書かない
        else:
            sd['latch'] = False
        self.model_changed(rebuild=False)

    def _build_slot_box(self, parent):
        p = wx.Panel(parent)
        v = wx.BoxSizer(wx.VERTICAL)
        self.slot_title = _bold(wx.StaticText(p, label=''))
        v.Add(self.slot_title, 0, wx.ALL, 4)

        self.row_kind, self.ch_kind = self._mk_row(p, '種類', lambda q: wx.Choice(q, choices=[KIND_ITEM]))
        self.row_label, self.txt_label = self._mk_row(p, 'ラベル', lambda q: wx.TextCtrl(q, size=(170, -1)))
        self.btn_glyph = wx.Button(self.row_label, label='印…', size=(46, -1))
        self.btn_glyph.SetToolTip('パッドの印 ({A} など) をラベルに入れる')
        self.row_label.GetSizer().Add(self.btn_glyph, 0, wx.ALIGN_CENTER_VERTICAL | wx.LEFT, 6)
        self.lbl_hint = _gray(wx.StaticText(p, label=''))
        self.row_glyph, self.ch_glyph = self._mk_row(
            p, '印 (glyph)', lambda q: wx.Choice(q, choices=['(自動)', '出さない'] + GLYPH_NAMES))
        self.lbl_glyph = _gray(wx.StaticText(p, label='自動 = ボタン番号から印を選んでラベルの横に出す。ラベルに {A} などを書いたときは自動の印は付かない。'))
        self.row_folder, self.ch_folder = self._mk_row(p, '入るフォルダ', lambda q: wx.Choice(q, choices=['']))
        self.row_cmd, self.ch_cmd = self._mk_row(
            p, '命令 (command)', lambda q: wx.Choice(q, choices=['(なし)'] + PANEL_COMMANDS))
        for r in (self.row_kind, self.row_label):
            v.Add(r, 0, wx.EXPAND | wx.ALL, 2)
        v.Add(self.lbl_hint, 0, wx.LEFT, 130)
        v.Add(self.row_glyph, 0, wx.EXPAND | wx.ALL, 2)
        v.Add(self.lbl_glyph, 0, wx.LEFT, 130)
        v.Add(self.row_folder, 0, wx.EXPAND | wx.ALL, 2)
        v.Add(self.row_cmd, 0, wx.EXPAND | wx.ALL, 2)

        # args: vjoy_button
        self.pnl_vjoy, self.txt_buttons = self._mk_row(p, 'ボタン番号', lambda q: wx.TextCtrl(q, size=(160, -1)))
        vj = wx.BoxSizer(wx.VERTICAL)
        vj.Add(self.pnl_vjoy, 0, wx.EXPAND | wx.ALL, 2)
        self.lbl_vjoy = _gray(wx.StaticText(p, label='1〜128。同時押しはカンマで区切る (例 3,5)。1 つなら {"button": N}、複数なら {"buttons": [..]}。'))
        v.Add(vj, 0, wx.EXPAND)
        v.Add(self.lbl_vjoy, 0, wx.LEFT, 130)
        # args: key (0.1.5)
        self.pnl_key, self.txt_keys = self._mk_row(p, 'キー', lambda q: wx.TextCtrl(q, size=(160, -1)))
        v.Add(self.pnl_key, 0, wx.EXPAND | wx.ALL, 2)
        self.lbl_key = _gray(wx.StaticText(p, label='キーボードのキー (例 1、F1、LSHIFT)。同時押しはカンマで区切る (例 LSHIFT,1)。'
                                                     'ゲームの窓が前にあるときだけ届く。'))
        v.Add(self.lbl_key, 0, wx.LEFT, 130)
        # args: brake
        self.pnl_brake = wx.Panel(p)
        bv = wx.BoxSizer(wx.VERTICAL)
        bv.Add(_gray(wx.StaticText(self.pnl_brake, label='brake の上書き (外した項目は、プロファイルの settings の brake.* を使う)')), 0, wx.ALL, 2)
        for spec in BRAKE_ARG_SPECS:
            row = ParamRow(self.pnl_brake, spec, self.on_brake_row, write_label='上書きする', strip_prefix='brake.')
            self.brake_rows.append(row)
            bv.Add(row, 0, wx.EXPAND)
        self.pnl_brake.SetSizer(bv)
        v.Add(self.pnl_brake, 0, wx.EXPAND | wx.LEFT, 10)
        # args: cruise
        self.pnl_cruise, self.ch_action = self._mk_row(
            p, 'cruise の動き', lambda q: wx.Choice(q, choices=['(既定: toggle)'] + CRUISE_ACTIONS))
        v.Add(self.pnl_cruise, 0, wx.EXPAND | wx.ALL, 2)
        self.lbl_cruise = _gray(wx.StaticText(p, label='toggle = トリガーの二度引きが要る。on / off / center = トリガー 1 回で実行。'))
        v.Add(self.lbl_cruise, 0, wx.LEFT, 130)
        # 0.1.7: VIEW のダブルクリック (項目の "double")
        self.pnl_dbl, self.ch_dbl = self._mk_row(
            p, 'ダブルクリック', lambda q: wx.Choice(q, choices=['(既定: vJoy ボタン {})'.format(VIEW_DOUBLE_BUTTON_DEFAULT),
                                                              'vJoy ボタン', 'キーボード', '使わない']))
        v.Add(self.pnl_dbl, 0, wx.EXPAND | wx.ALL, 2)
        self.pnl_dbl_val, self.txt_dbl = self._mk_row(p, '  番号 / キー', lambda q: wx.TextCtrl(q, size=(160, -1)))
        v.Add(self.pnl_dbl_val, 0, wx.EXPAND | wx.ALL, 2)
        self.lbl_dbl = _gray(wx.StaticText(
            p, label='VIEW を二度引き (スティックで実行する項目は二度倒し) したときに押すもの。ボタンは 1〜128 の番号 1 つ、\n'
                     'キーは名前 (カンマで同時押し)。押している間は VIEW を止め、RX / RY は中央。'))
        v.Add(self.lbl_dbl, 0, wx.LEFT, 130)
        self._dbl_unknown = False

        self.row_exec, self.ch_exec = self._mk_row(p, '実行 (exec)', lambda q: wx.Choice(q, choices=['(既定: tilt)', 'tilt', 'trigger']))
        self.row_hold, self.ch_hold = self._mk_row(p, '押しっぱなし (hold)', lambda q: wx.Choice(q, choices=['(既定)', 'true', 'false']))
        self.row_blocka, self.ch_blocka = self._mk_row(p, 'A を封じる (block_a)', lambda q: wx.Choice(q, choices=['(既定)', 'true', 'false']))
        self.row_latch, self.ch_latch = self._mk_row(p, '選びが残る (latch)', lambda q: wx.Choice(q, choices=['(既定)', 'true', 'false']))
        self.row_hud, self.ch_hud = self._mk_row(p, 'HUD の印 (hud)', lambda q: wx.Choice(q, choices=['(なし)'] + HUD_MARKS))
        for r in (self.row_exec, self.row_hold, self.row_blocka, self.row_latch, self.row_hud):
            v.Add(r, 0, wx.EXPAND | wx.ALL, 2)
        self.lbl_misc = _gray(wx.StaticText(
            p, label='exec = 右パネルだけ (tilt はスティックを倒す、trigger はトリガー)。hold = 操作が続く間ボタンを押し続ける。\n'
                     'block_a = 選んでいる間、A ボタンをゲームへ出さない。hud = 押している間、その HUD の印を光らせる。\n'
                     'latch = false にすると、スティックを中央に戻したとき選びが消えて、前に選んでいた項目に戻る (右の TGT など)。'))
        v.Add(self.lbl_misc, 0, wx.LEFT | wx.TOP, 6)
        p.SetSizer(v)

        self.ch_kind.Bind(wx.EVT_CHOICE, self.on_kind)
        self.txt_label.Bind(wx.EVT_TEXT, self.on_form)
        self.btn_glyph.Bind(wx.EVT_BUTTON, self.on_glyph_button)
        self.ch_glyph.Bind(wx.EVT_CHOICE, self.on_form)
        self.ch_folder.Bind(wx.EVT_CHOICE, self.on_form)
        self.ch_cmd.Bind(wx.EVT_CHOICE, self.on_command)
        self.txt_buttons.Bind(wx.EVT_TEXT, self.on_form)
        self.txt_keys.Bind(wx.EVT_TEXT, self.on_form)
        self.ch_action.Bind(wx.EVT_CHOICE, self.on_form)
        self.ch_dbl.Bind(wx.EVT_CHOICE, self.on_form)       # 0.1.7
        self.txt_dbl.Bind(wx.EVT_TEXT, self.on_form)
        for c in (self.ch_exec, self.ch_hold, self.ch_blocka, self.ch_latch, self.ch_hud):
            c.Bind(wx.EVT_CHOICE, self.on_form)
        return p

    # ---- モデルが読み込まれたとき ----
    def on_model_loaded(self):
        self.cur = None
        self.cur_item = None
        self.rebuild_tree(None)
        self.refresh_all_views()
        self.refresh_previews_later()

    def refresh_previews_later(self):
        """見本を今すぐ描き直し、画面ができたあとにもう一度描き直す。"""
        self._force_previews()
        try:
            wx.CallAfter(self._force_previews)
        except Exception:
            pass

    def _force_previews(self):
        for pv in (self.preview_l, self.preview_r):
            try:
                pv.Refresh()
                pv.Update()
            except Exception:
                pass

    def on_shown(self):
        """タブが前に出たとき: 配置を整えて、見本を描く。"""
        try:
            self.Layout()
            self.refresh_preview()
        except Exception:
            pass
        self.refresh_previews_later()

    # ---- 木 ----
    def _slot_range(self, table, root):
        """木に出す番号を数字順で返す: (番号, 書いてあるか)。隙間は空きとして出す。下の階層は 2 から。"""
        start = 1 if root else 2
        written = [s for s in valid_slots(table, root)]
        top = max([int(s) for s in written] + [start - 1])
        return [(str(i), str(i) in written) for i in range(start, top + 1)]

    def _item_text(self, slot, row):
        label = str(row.get('label', ''))
        t = row.get('type')
        extra = ''
        if t in ('NONE', 'REST'):
            extra = '  [{}]'.format(t)
        elif row.get('folder') is not None:
            extra = '  → {}'.format(row.get('folder'))
        elif row.get('command'):
            extra = '  ({})'.format(row.get('command'))
        return '{}: {}{}'.format(slot, label, extra)

    def rebuild_tree(self, select):
        """木を作り直す。select = 選び直したい印。見つからなければ近い親を選ぶ。"""
        self.rebuilding = True
        old_first = None
        try:                            # 作り直す前に、画面の一番上に見えている印を覚える
            it = self.tree.GetFirstVisibleItem()
            if it.IsOk():
                old_first = self.tree.GetItemData(it)
        except Exception:
            old_first = None
        self.tree.Freeze()
        try:
            self.tree.DeleteAllItems()
            self.node_of = {}
            root = self.tree.AddRoot('panels')
            data = self.model.data
            # 左
            lnode = self.tree.AppendItem(root, 'left_game  (左パネル)')
            self.tree.SetItemData(lnode, ('side', 'left'))
            self.node_of[('side', 'left')] = lnode
            folders = get_folders(data)
            rootname = panel_root_name(data)
            if folders:
                names = [rootname] if rootname in folders else []
                names += [n for n in folders if n != rootname]
                for fname in names:
                    key = ('folder', 'left', fname)
                    fnode = self.tree.AppendItem(lnode, '{}{}'.format(fname, '  (ルート)' if fname == rootname else ''))
                    self.tree.SetItemData(fnode, key)
                    self.node_of[key] = fnode
                    table = folders[fname]
                    if isinstance(table, dict):
                        self._add_slot_nodes(fnode, 'left', fname, table, fname == rootname)
            # 右
            rnode = self.tree.AppendItem(root, 'right_game  (右パネル)')
            self.tree.SetItemData(rnode, ('side', 'right'))
            self.node_of[('side', 'right')] = rnode
            rtable = get_table(data, 'right', 'items')
            if rtable is not None:
                self._add_slot_nodes(rnode, 'right', 'items', rtable, True)
            self.tree.ExpandAll()
        finally:
            self.tree.Thaw()
            self.rebuilding = False
        target = select if select in self.node_of else None
        if target is None and select is not None:
            if select[0] == 'slot':
                fk = ('folder', 'left', select[2]) if select[1] == 'left' else ('side', 'right')
                target = fk if fk in self.node_of else None
        if target is None:
            target = ('side', 'left')
        self.tree.SelectItem(self.node_of[target])
        try:                            # 位置をできるだけ元に戻し、選んだ行は必ず見えるようにする
            if old_first is not None and old_first in self.node_of:
                self.tree.ScrollTo(self.node_of[old_first])
            self.tree.EnsureVisible(self.node_of[target])
            self.tree.Refresh()
        except Exception:
            pass
        self.on_selection(target)

    def _add_slot_nodes(self, parent, side, fname, table, root):
        if not root:
            key = ('back', side, fname)
            n = self.tree.AppendItem(parent, '1: (戻る・予約)')
            self.tree.SetItemData(n, key)
            self.tree.SetItemTextColour(n, wx.Colour(*GRAY))
        for slot, written in self._slot_range(table, root):
            key = ('slot', side, fname, slot)
            if written:
                n = self.tree.AppendItem(parent, self._item_text(slot, table[slot]))
            else:
                n = self.tree.AppendItem(parent, '{}: (空)'.format(slot))
                self.tree.SetItemTextColour(n, wx.Colour(200, 40, 190))
            self.tree.SetItemData(n, key)
            self.node_of[key] = n
        for slot in sorted(table.keys(), key=_slot_sort_key):
            if slot in [s for s, w in self._slot_range(table, root)]:
                continue
            key = ('slot', side, fname, slot)
            row = table[slot]
            text = self._item_text(slot, row) if isinstance(row, dict) else '{}: ?'.format(slot)
            n = self.tree.AppendItem(parent, '!' + text)
            self.tree.SetItemData(n, key)
            self.tree.SetItemTextColour(n, wx.Colour(*RED))
            self.node_of[key] = n

    def on_tree_sel(self, event):
        if self.rebuilding:
            return
        item = event.GetItem()
        if not item.IsOk():
            return
        self.on_selection(self.tree.GetItemData(item))

    def on_selection(self, key):
        self.cur = key
        self.cur_item = None
        if key is not None and key[0] == 'slot':
            table = get_table(self.model.data, key[1], key[2])
            row = table.get(key[3]) if table is not None else None
            self.cur_item = row if isinstance(row, dict) else None
        self.show_form()
        self.refresh_all_views()

    # ---- フォーム ----
    def show_form(self):
        key = self.cur
        self.loading = True
        try:
            kind = key[0] if key else None
            self.info.Show(kind not in ('folder', 'slot'))
            self.box_folder.Show(kind == 'folder')
            self.box_slot.Show(kind == 'slot')
            self.box_side.Show(kind == 'side')
            if kind == 'side':
                sd = get_side(self.model.data, key[1])
                self.chk_latch.SetValue(not (isinstance(sd, dict) and sd.get('latch') is False))
            if kind == 'side':
                self.info.SetLabel('左パネル (left_game): フォルダを入れ子にできる。\n右パネル (right_game): 1 階層だけ。フォルダは書けません。'
                                   if key[1] == 'left' else
                                   '右パネル (right_game): 1 階層だけ。フォルダは書けません。\n「スロットを足す」で項目を足せます。')
            elif kind == 'back':
                self.info.SetLabel('1 番は下の階層の「戻る」に予約されています。ここには書けません。')
            elif key is None:
                self.info.SetLabel('左の木からスロットかフォルダを選んでください。')
            if kind == 'folder':
                rootname = panel_root_name(self.model.data)
                self.folder_title.SetLabel('フォルダ: {}{}'.format(key[2], '  (ルート)' if key[2] == rootname else ''))
                self.txt_fname.ChangeValue(key[2])
                self.btn_root.Enable(key[2] != rootname)
            if kind == 'slot':
                self.load_slot_form()
        finally:
            self.loading = False
        self.form.Layout()
        self.form.FitInside()

    def load_slot_form(self):
        _, side, fname, slot = self.cur
        item = self.cur_item
        is_left = side == 'left'
        self.slot_title.SetLabel('{} パネル / {} / スロット {}'.format('左' if is_left else '右', fname if is_left else '', slot).replace(' /  /', ' /'))
        kinds = [KIND_ITEM] + ([KIND_FOLDER] if is_left else []) + [KIND_NONE, KIND_REST, KIND_EMPTY]
        self.ch_kind.Clear()
        for k in kinds:
            self.ch_kind.Append(k)
        if item is None:
            kind = KIND_EMPTY
        elif item.get('type') == 'NONE':
            kind = KIND_NONE
        elif item.get('type') == 'REST':
            kind = KIND_REST
        elif item.get('folder') is not None and is_left:
            kind = KIND_FOLDER
        else:
            kind = KIND_ITEM
        self.ch_kind.SetSelection(kinds.index(kind))
        has = item is not None
        self.txt_label.ChangeValue(str(item.get('label', '')) if has else '')
        self.txt_label.Enable(has)
        self.btn_glyph.Enable(has)
        self._update_label_hint()
        self.row_glyph.Show(has)
        self.lbl_glyph.Show(has)
        self._load_glyph_choice(item.get('glyph') if has else None)
        # フォルダ
        self.ch_folder.Clear()
        names = [n for n in (get_folders(self.model.data) or {})]
        for n in names:
            self.ch_folder.Append(str(n))
        if has and item.get('folder') is not None:
            i = self.ch_folder.FindString(str(item['folder']))
            if i == wx.NOT_FOUND:
                i = self.ch_folder.Append(str(item['folder']))
            self.ch_folder.SetSelection(i)
        show_folder = is_left and kind == KIND_FOLDER
        self.row_folder.Show(show_folder)
        # 命令
        show_cmd = has and kind == KIND_ITEM
        self.row_cmd.Show(show_cmd)
        cmd = item.get('command') if has else None
        self.ch_cmd.Clear()
        for c in ['(なし)'] + PANEL_COMMANDS:
            self.ch_cmd.Append(c)
        if cmd is None:
            self.ch_cmd.SetSelection(0)
        else:
            i = self.ch_cmd.FindString(str(cmd))
            if i == wx.NOT_FOUND:
                i = self.ch_cmd.Append(str(cmd))
            self.ch_cmd.SetSelection(i)
        args = item.get('args') if has and isinstance(item.get('args'), dict) else {}
        # args の部品
        self.pnl_vjoy.Show(show_cmd and cmd == 'vjoy_button')
        self.lbl_vjoy.Show(show_cmd and cmd == 'vjoy_button')
        self.pnl_key.Show(show_cmd and cmd == 'key')
        self.lbl_key.Show(show_cmd and cmd == 'key')
        self.txt_keys.ChangeValue(','.join(key_args_names(args)))
        self.pnl_brake.Show(show_cmd and cmd == 'brake')
        self.pnl_cruise.Show(show_cmd and cmd == 'cruise')
        self.lbl_cruise.Show(show_cmd and cmd == 'cruise')
        is_view = show_cmd and cmd == 'view'                # 0.1.7: VIEW のダブルクリック
        self.pnl_dbl.Show(is_view)
        self.pnl_dbl_val.Show(is_view)
        self.lbl_dbl.Show(is_view)
        self._load_double(item.get('double', _NO_DOUBLE) if has else _NO_DOUBLE)
        if isinstance(args.get('buttons'), list):
            self.txt_buttons.ChangeValue(','.join(str(b) for b in args['buttons']))
        elif 'button' in args:
            self.txt_buttons.ChangeValue(str(args['button']))
        else:
            self.txt_buttons.ChangeValue('')
        for row in self.brake_rows:
            k = row.spec['key'][len('brake.'):]
            row.load(k in args, args.get(k))
        act = args.get('action')
        i = self.ch_action.FindString(str(act)) if act is not None else 0
        self.ch_action.SetSelection(i if i != wx.NOT_FOUND else 0)
        # その他
        self.row_exec.Show(has and not is_left)
        self.row_hold.Show(has)
        self.row_blocka.Show(has)
        self.row_latch.Show(has)
        self.row_hud.Show(has)
        self.lbl_misc.Show(has)
        self._set_choice(self.ch_exec, item.get('exec') if has else None, ['tilt', 'trigger'], 1)
        self._set_tri(self.ch_hold, item.get('hold') if has else None)
        self._set_tri(self.ch_blocka, item.get('block_a') if has else None)
        self._set_tri(self.ch_latch, item.get('latch') if has else None)
        self._hud_opts = hud_mark_options(self.model.data)          # 0.1.15: 通知の段の名前も
        cur = item.get('hud') if has else None
        if cur is not None and cur not in self._hud_opts and str(cur).strip().upper() in self._hud_opts:
            cur = str(cur).strip().upper()
        if cur is not None and cur not in self._hud_opts:
            self._hud_opts.append(cur)                                  # 知らない値もそのまま残す
        self.ch_hud.SetItems(['(なし)'] + [str(o) for o in self._hud_opts])
        self._set_choice(self.ch_hud, cur, self._hud_opts, 1)
        self.box_slot.Layout()

    def _load_glyph_choice(self, value):
        """glyph の選び: 0 = 自動 (キー無し)、1 = false、2 以降 = 印の名前。知らない値はそのまま残す行を足す。"""
        ch = self.ch_glyph
        while ch.GetCount() > 2 + len(GLYPH_NAMES):
            ch.Delete(ch.GetCount() - 1)
        if value is None:
            ch.SetSelection(0)
        elif value is False:
            ch.SetSelection(1)
        elif isinstance(value, str) and value in GLYPH_NAMES:
            ch.SetSelection(2 + GLYPH_NAMES.index(value))
        else:
            ch.SetSelection(ch.Append('(不明) {}'.format(json.dumps(value, ensure_ascii=False))))

    def on_glyph_button(self, event):
        """ラベルの横の「印…」: 印の一覧を出し、選んだ印を {A} の形でカーソルの位置に入れる。"""
        if self.cur_item is None:
            return
        try:
            pos = self.txt_label.GetInsertionPoint()
            pop = GlyphPopup(self, lambda name: self._insert_glyph(name, pos))
            h = self.btn_glyph.GetSize()[1]
            pop.Position(self.btn_glyph.ClientToScreen((0, h)), (0, 0))
            pop.Popup()
            self._glyph_popup = pop
        except Exception as e:
            print('[VC] 印の一覧を開けません: {}'.format(e))
            self.frame.set_status('印の一覧を開けません: {}'.format(e))

    def _insert_glyph(self, name, pos):
        if self.cur_item is None:
            return
        try:
            self.txt_label.SetInsertionPoint(min(pos, self.txt_label.GetLastPosition()))
            self.txt_label.WriteText('{' + name + '}')      # 文字が変わるので on_form が項目に書き戻す
            self.txt_label.SetFocus()
        except Exception as e:
            print('[VC] 印を入れられません: {}'.format(e))

    @staticmethod
    def _set_choice(ch, value, options, offset):
        if value is None:
            ch.SetSelection(0)
        elif value in options:
            ch.SetSelection(options.index(value) + offset)
        else:
            ch.SetSelection(0)

    @staticmethod
    def _set_tri(ch, value):
        ch.SetSelection(1 if value is True else (2 if value is False else 0))

    @staticmethod
    def _get_tri(ch):
        return (None, True, False)[ch.GetSelection()]

    def _update_label_hint(self):
        text = self.txt_label.GetValue()
        bad = sorted(set(c for c in label_plain_chars(text) if c not in LABEL_OK_CHARS))
        unknown = [v for k, v in split_label_tokens(text) if k == 'u']
        self.lbl_hint.SetLabel('HUD の文字で出せない字: {}'.format(' '.join(bad)[:30]) if bad else
                               'HUD は英大文字・数字・空白 / . - + を出せます。{A} などはパッドの印 (「印…」で入れる)')
        if unknown:
            self.lbl_hint.SetLabel('知らない印: {} (字として描かれます)'.format(' '.join(unknown)[:40]))

    # ---- フォームの変更 ----
    def on_kind(self, event):
        if self.loading or self.cur is None or self.cur[0] != 'slot':
            return
        _, side, fname, slot = self.cur
        kind = self.ch_kind.GetString(self.ch_kind.GetSelection())
        table = get_table(self.model.data, side, fname, create=True)
        if kind == KIND_EMPTY:
            if slot in table:
                del table[slot]
            self.model_changed(rebuild=True)
            return
        item = table.get(slot)
        if not isinstance(item, dict):
            item = collections.OrderedDict()
            item['label'] = NEW_ITEM_LABEL
            table[slot] = item
        if kind == KIND_FOLDER:
            others = [n for n in (get_folders(self.model.data) or {}) if n != fname]
            if not others:
                self.frame.set_status('入れるフォルダがありません。先に「フォルダを足す」を押してください')
                self.model_changed(rebuild=True)
                return
            item.pop('type', None)
            item['folder'] = others[0]
        elif kind in (KIND_NONE, KIND_REST):
            item.pop('folder', None)
            item['type'] = kind
        else:
            item.pop('folder', None)
            if item.get('type') in ('NONE', 'REST'):
                del item['type']
        self.model_changed(rebuild=True)

    def on_command(self, event):
        if self.loading or self.cur_item is None:
            return
        sel = self.ch_cmd.GetString(self.ch_cmd.GetSelection())
        item = self.cur_item
        if sel == '(なし)':
            item.pop('command', None)
        else:
            item['command'] = sel
        item.pop('args', None)
        self.model_changed(rebuild=False, reload_form=True)

    def on_brake_row(self, row):
        self.on_form(None)

    def on_form(self, event):
        """フォームの値を項目 (dict) に書き戻す。kind / command を変えるときは on_kind / on_command が先に直す。"""
        if event is not None:
            event.Skip()
        if self.loading or self.cur_item is None:
            return
        item = self.cur_item
        text = self.txt_label.GetValue()
        if text != '' or 'label' in item:
            item['label'] = text
        self._update_label_hint()
        kind = self.ch_kind.GetString(self.ch_kind.GetSelection())
        if kind == KIND_FOLDER and self.ch_folder.GetSelection() != wx.NOT_FOUND:
            item['folder'] = self.ch_folder.GetString(self.ch_folder.GetSelection())
        side = self.cur[1]
        if side == 'right':
            i = self.ch_exec.GetSelection()
            if i <= 0:
                item.pop('exec', None)
            else:
                item['exec'] = ('tilt', 'trigger')[i - 1]
        for key, ch in (('hold', self.ch_hold), ('block_a', self.ch_blocka), ('latch', self.ch_latch)):
            v = self._get_tri(ch)
            if v is None:
                item.pop(key, None)
            else:
                item[key] = v
        i = self.ch_glyph.GetSelection()
        if i == 0:
            item.pop('glyph', None)
        elif i == 1:
            item['glyph'] = False
        elif i < 2 + len(GLYPH_NAMES):
            item['glyph'] = GLYPH_NAMES[i - 2]      # 「(不明)」の行 (それより後ろ) のときは、書いてある値をそのまま残す
        i = self.ch_hud.GetSelection()
        opts = getattr(self, '_hud_opts', None) or list(HUD_MARKS)
        if i <= 0 or i - 1 >= len(opts):
            item.pop('hud', None)
        else:
            item['hud'] = opts[i - 1]
        if kind == KIND_ITEM:
            self._write_args(item)
            self._write_double(item)                        # 0.1.7
        self.model_changed(rebuild=False)

    def _load_double(self, d):
        """(0.1.7) 項目の double をダブルクリックの欄に出す。知らない形なら (既定) を見せて、保存のときに書き換えない。"""
        self._dbl_unknown = False
        sel, text = 0, ''
        if d is _NO_DOUBLE:
            pass
        elif d is None or d is False:
            sel = 3
        elif isinstance(d, dict) and d.get('command') == 'vjoy_button' and isinstance((d.get('args') or {}).get('button'), int):
            sel, text = 1, str(d['args']['button'])
        elif isinstance(d, dict) and d.get('command') == 'key' and key_args_names(d.get('args') or {}):
            sel, text = 2, ','.join(key_args_names(d['args']))
        else:
            self._dbl_unknown = True
        self.ch_dbl.SetSelection(sel)
        self.txt_dbl.ChangeValue(text)

    def _write_double(self, item):
        """(0.1.7) ダブルクリックの欄を項目の double に書く。命令が view でなければ double を消す。"""
        if item.get('command') != 'view':
            item.pop('double', None)
            return
        if self._dbl_unknown:
            return                                          # 手で書いた知らない形は残す
        i = self.ch_dbl.GetSelection()
        raw = self.txt_dbl.GetValue().replace('、', ',').replace(' ', '')
        if i <= 0:
            item.pop('double', None)
        elif i == 3:
            item['double'] = None
        elif i == 1:
            if raw.isdigit() and 1 <= int(raw) <= 128:
                item['double'] = collections.OrderedDict([('command', 'vjoy_button'),
                                                          ('args', collections.OrderedDict([('button', int(raw))]))])
            else:
                self.frame.set_status('ダブルクリックのボタン番号は 1〜128 の整数 1 つです (今の入力は保存に入れていません)')
        else:
            names = [k.upper() for k in raw.split(',') if k]
            bad = [k for k in names if not is_key_name(k)]
            if not names or bad:
                self.frame.set_status('ダブルクリックのキーの名前を書いてください: {} (今の入力は保存に入れていません)'.format(', '.join(bad) or '空'))
            else:
                args = collections.OrderedDict([('key', names[0])] if len(names) == 1 else [('keys', names)])
                item['double'] = collections.OrderedDict([('command', 'key'), ('args', args)])

    def _write_args(self, item):
        cmd = item.get('command')
        args = item.get('args')
        if not isinstance(args, dict):
            args = collections.OrderedDict()
        if cmd == 'vjoy_button':
            raw = self.txt_buttons.GetValue().replace('、', ',').replace(' ', '')
            nums = []
            ok = True
            if raw:
                for p in raw.split(','):
                    if p == '':
                        continue
                    if p.isdigit() and 1 <= int(p) <= 128:
                        nums.append(int(p))
                    else:
                        ok = False
            if not ok:
                self.frame.set_status('ボタン番号は 1〜128 の整数をカンマで区切ってください (今の入力は保存に入れていません)')
            else:
                args.pop('button', None)
                args.pop('buttons', None)
                if len(nums) == 1:
                    args['button'] = nums[0]
                elif len(nums) > 1:
                    args['buttons'] = nums
        elif cmd == 'key':
            names = [p.strip().upper() for p in self.txt_keys.GetValue().replace('、', ',').split(',') if p.strip()]
            bad = [k for k in names if not is_key_name(k)]
            if bad:
                self.frame.set_status('知らないキーの名前です: {} (今の入力は保存に入れていません)'.format(', '.join(bad)))
            else:
                args.pop('key', None)
                args.pop('keys', None)
                if len(names) == 1:
                    args['key'] = names[0]
                elif len(names) > 1:
                    args['keys'] = names
        elif cmd == 'brake':
            for row in self.brake_rows:
                k = row.spec['key'][len('brake.'):]
                if row.chk.GetValue():
                    args[k] = row.get_value()
                else:
                    args.pop(k, None)
        elif cmd == 'cruise':
            i = self.ch_action.GetSelection()
            if i <= 0:
                args.pop('action', None)
            else:
                args['action'] = CRUISE_ACTIONS[i - 1]
        else:
            return
        if args:
            item['args'] = args
        else:
            item.pop('args', None)

    # ---- 追加・削除・移動 ----
    def _context(self):
        """今の選びから (side, fname) を決める。何も無ければ左のルート。"""
        key = self.cur
        data = self.model.data
        if key is None or key[0] == 'side':
            side = key[1] if key else 'left'
            return side, (panel_root_name(data) if side == 'left' else 'items')
        if key[0] == 'folder':
            return 'left', key[2]
        return key[1], key[2]

    def on_add_slot(self, event):
        side, fname = self._context()
        data = self.model.data
        table = get_table(data, side, fname, create=True)
        root = is_root_level(data, side, fname)
        free = None
        for i in range(1 if root else 2, PANEL_SLOT_MAX + 1):
            if str(i) not in table:
                free = str(i)
                break
        if free is None:
            self.frame.set_status('この階層は {} 個で満杯です'.format(PANEL_SLOT_MAX))
            return
        item = collections.OrderedDict()
        item['label'] = NEW_ITEM_LABEL
        table[free] = item
        self.model_changed(rebuild=True, select=('slot', side, fname, free))

    def on_delete(self, event):
        key = self.cur
        data = self.model.data
        if key is None:
            return
        if key[0] == 'slot':
            table = get_table(data, key[1], key[2])
            if table is not None and key[3] in table:
                del table[key[3]]
                self.model_changed(rebuild=True)
        elif key[0] == 'folder':
            if key[2] == panel_root_name(data):
                self.frame.set_status('ルートのフォルダは消せません')
                return
            if wx.MessageBox("フォルダ '{}' を、中身ごと消しますか?".format(key[2]), '確認', wx.YES_NO | wx.ICON_QUESTION) != wx.YES:
                return
            folders = get_folders(data)
            if folders is not None and key[2] in folders:
                del folders[key[2]]
                self.model_changed(rebuild=True)
        else:
            self.frame.set_status('消せるのはスロットとフォルダです')

    def on_add_folder(self, event):
        dlg = wx.TextEntryDialog(self, 'フォルダの名前 (英数字のほうが安全です)', 'フォルダを足す', 'sub')
        try:
            if dlg.ShowModal() != wx.ID_OK:
                return
            name = dlg.GetValue().strip()
        finally:
            dlg.Destroy()
        if not name:
            return
        folders = get_folders(self.model.data, create=True)
        if name in folders:
            self.frame.set_status("フォルダ '{}' はもうあります".format(name))
            return
        folders[name] = collections.OrderedDict()
        self.model_changed(rebuild=True, select=('folder', 'left', name))

    def on_move(self, delta):
        key = self.cur
        if key is None or key[0] != 'slot':
            return
        _, side, fname, slot = key
        data = self.model.data
        if not slot.isdigit():
            return
        new = int(slot) + delta
        root = is_root_level(data, side, fname)
        if new < (1 if root else 2) or new > PANEL_SLOT_MAX:
            self.frame.set_status('これ以上は動かせません')
            return
        table = get_table(data, side, fname)
        if table is None or slot not in table:
            return
        new_s = str(new)
        a = table[slot]
        b = table.get(new_s)
        table[new_s] = a
        if b is not None:
            table[slot] = b
        else:
            del table[slot]
        self.model_changed(rebuild=True, select=('slot', side, fname, new_s))

    def on_rename(self, event):
        key = self.cur
        if key is None or key[0] != 'folder':
            return
        old = key[2]
        new = self.txt_fname.GetValue().strip()
        folders = get_folders(self.model.data)
        if not new or new == old or folders is None:
            return
        if new in folders:
            self.frame.set_status("フォルダ '{}' はもうあります".format(new))
            return
        renamed = collections.OrderedDict()
        for n in folders:
            renamed[new if n == old else n] = folders[n]
        sd = get_side(self.model.data, 'left')
        sd['folders'] = renamed
        if str(sd.get('root', 'main')) == old:
            sd['root'] = new
        for n in renamed:
            t = renamed[n]
            if isinstance(t, dict):
                for slot in t:
                    row = t[slot]
                    if isinstance(row, dict) and row.get('folder') == old:
                        row['folder'] = new
        self.model_changed(rebuild=True, select=('folder', 'left', new))

    def on_make_root(self, event):
        key = self.cur
        if key is None or key[0] != 'folder':
            return
        sd = get_side(self.model.data, 'left', create=True)
        sd['root'] = key[2]
        self.model_changed(rebuild=True, select=key)

    # ---- 変更のあとの片づけ ----
    def model_changed(self, rebuild=False, select=None, reload_form=False):
        self.frame.mark_dirty()
        if rebuild:
            self.rebuild_tree(select if select is not None else self.cur)
            return
        if self.cur is not None and self.cur[0] == 'slot' and self.cur_item is not None and self.cur in self.node_of:
            node = self.node_of[self.cur]
            text = self._item_text(self.cur[3], self.cur_item)
            try:
                if self.tree.GetItemText(node) != text:     # 変わったときだけ。その行だけ書き換える
                    self.tree.SetItemText(node, text)
                    self.tree.RefreshRect(self.tree.GetClientRect())
            except Exception:
                pass
        if reload_form:
            self.loading = True
            try:
                self.load_slot_form()
            finally:
                self.loading = False
            self.form.Layout()
            self.form.FitInside()
        self.refresh_all_views()

    def refresh_all_views(self):
        self.refresh_preview()
        self.refresh_validation()

    def refresh_preview(self):
        """左右 2 つの見本を作り直す。左 = 今の階層 (右を選んでいる間は最後に見た左の階層。無ければルート)。"""
        key = self.cur
        data = self.model.data
        root = panel_root_name(data)
        if key is not None:
            side, fname = self._context()
            if side == 'left':
                self.left_fname = fname
        folders = get_folders(data)
        if self.left_fname is None or not folders or self.left_fname not in folders:
            self.left_fname = root
        lname = self.left_fname
        hl_l = hl_r = None
        if key is not None and key[0] == 'slot':
            try:
                idx = int(key[3]) - 1
            except Exception:
                idx = None
            if idx is not None and idx >= 0:
                if key[1] == 'left' and key[2] == lname:
                    hl_l = idx
                elif key[1] == 'right':
                    hl_r = idx
        self.preview_l.set_level(level_entries(data, 'left', lname, True), '左 ' + lname, hl_l)
        self.preview_r.set_level(level_entries(data, 'right', 'items', True), '右 items', hl_r)

    def refresh_validation(self):
        problems = validate_panels(self.model.data)
        if self.last_problems is not None and self.last_problems == problems:
            return                      # 変わっていなければ作り直さない (ちらつきと黒い行を避ける)
        self.last_problems = [tuple(p) for p in problems]
        bg = self.val.GetBackgroundColour()
        self.val.Freeze()
        try:
            self._fill_validation(problems, bg)
        finally:
            self.val.Thaw()

    def _fill_validation(self, problems, bg):
        self.val.DeleteAllItems()
        label = {'error': 'エラー', 'warn': '警告', 'info': '情報'}
        colour = {'error': RED, 'warn': ORANGE, 'info': GRAY}
        if not problems:
            problems = [('info', '', '警告はありません')]
        for i, (lv, where, msg) in enumerate(problems):
            self.val.InsertItem(i, label.get(lv, lv))
            self.val.SetItem(i, 1, where)
            self.val.SetItem(i, 2, msg)
            self.val.SetItemTextColour(i, wx.Colour(*colour.get(lv, GRAY)))
            try:                        # 文字色だけ決めると行の背景が黒くなる環境があるので、背景も明示する
                self.val.SetItemBackgroundColour(i, bg)
            except Exception:
                pass


# ==============================================================================
# 窓
# ==============================================================================
class MainFrame(wx.Frame):
    def __init__(self, first_profile=None, log_path=None, status_path=None, cmd_path=None, alive_path=None):
        wx.Frame.__init__(self, None, title='VC コンソール  v{}'.format(VC_GUI_VERSION), size=WINDOW_SIZE)
        self.status_path = status_path or STATUS_PATH
        self.cmd_path = cmd_path or CMD_PATH
        self.alive_path = alive_path or ALIVE_PATH
        self.cockpit_status = None      # 最後に読んだ状態 (止まっていれば None)
        self.model = ProfileModel()
        self.profile_paths = []
        load_pad_font()                 # 印の字体を先に登録する (読めなくても落とさない)
        self.CreateStatusBar()
        self.SetMinSize((900, 600))

        root = wx.Panel(self)
        # コクピットの状態の帯 (どのタブでも出す)
        self.head_st = _bold(wx.StaticText(root, label=cockpit_summary(None)))
        # プロファイルの選び (0.1.5: どのタブでも出す。選ぶと VR 内のプロファイルも切り替える (SWITCH_COCKPIT_ON_CHOOSE))
        self.bar = wx.Panel(root)
        bh = wx.BoxSizer(wx.HORIZONTAL)
        bh.Add(wx.StaticText(self.bar, label='プロファイル:'), 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 6)
        self.ch_profile = wx.Choice(self.bar, size=(240, -1))
        bh.Add(self.ch_profile, 0, wx.RIGHT, 6)
        self.btn_reload = wx.Button(self.bar, label='再読込 (元に戻す)')
        self.btn_save = wx.Button(self.bar, label='保存')
        self.btn_saveas = wx.Button(self.bar, label='別名で保存')
        for b in (self.btn_reload, self.btn_save, self.btn_saveas):
            bh.Add(b, 0, wx.RIGHT, 6)
        self.dirty_st = _bold(wx.StaticText(self.bar, label=''))
        bh.Add(self.dirty_st, 0, wx.ALIGN_CENTER_VERTICAL | wx.LEFT, 8)
        self.bar.SetSizer(bh)

        self.nb = wx.Notebook(root)
        self.cockpit_tab = CockpitTab(self.nb, self)
        self.log_tab = LogTab(self.nb, self, log_path)
        self.config_tab = ConfigTab(self.nb, self)
        self.settings_tab = SettingsTab(self.nb, self)
        self.button_tab = ButtonTab(self.nb, self)
        self.panel_tab = PanelTab(self.nb, self)
        self.nb.AddPage(self.cockpit_tab, 'コクピット')
        self.nb.AddPage(self.log_tab, 'ログ')
        self.nb.AddPage(self.config_tab, '設定')
        self.nb.AddPage(self.settings_tab, 'プロファイル')
        self.nb.AddPage(self.button_tab, 'ボタン')
        self.nb.AddPage(self.panel_tab, 'パネル')

        v = wx.BoxSizer(wx.VERTICAL)
        v.Add(self.head_st, 0, wx.LEFT | wx.RIGHT | wx.TOP, 8)
        v.Add(self.bar, 0, wx.ALL, 6)
        v.Add(self.nb, 1, wx.EXPAND)
        root.SetSizer(v)

        self.ch_profile.Bind(wx.EVT_CHOICE, self.on_choose_profile)
        self.btn_reload.Bind(wx.EVT_BUTTON, self.on_reload)
        self.btn_save.Bind(wx.EVT_BUTTON, self.on_save)
        self.btn_saveas.Bind(wx.EVT_BUTTON, self.on_save_as)
        self.nb.Bind(wx.EVT_NOTEBOOK_PAGE_CHANGED, self.on_page)
        self.Bind(wx.EVT_CLOSE, self.on_close)

        if not first_profile:                       # 0.1.5: 動いているコクピットのプロファイルから始める
            try:
                st0 = read_cockpit_status(self.status_path)
                if st0 and st0.get('profile_file'):
                    first_profile = os.path.basename(str(st0['profile_file']))
            except Exception:
                pass
        self.fill_profile_choice(select_name=first_profile or DEFAULT_PROFILE_FILE)
        self.load_selected(ask=False)
        root.Layout()

        # 1 秒ごとに、生存の印を書き、本体の状態を読む
        self.tick_timer = wx.Timer(self)
        self.Bind(wx.EVT_TIMER, self.on_tick, self.tick_timer)
        self.on_tick(None)
        self.tick_timer.Start(TICK_MS)

    # ---- 共通 ----
    def set_status(self, text):
        try:
            self.SetStatusText(text)
        except Exception:
            pass

    def mark_dirty(self):
        self.model.dirty = True
        self.update_dirty_label()

    def update_dirty_label(self):
        self.dirty_st.SetLabel('* 保存していない変更があります' if self.model.dirty else '')
        self.bar.Layout()

    def on_tick(self, event):
        """1 秒ごと: 生存の印を書く → 状態を読んで帯とコクピットのタブに出す。"""
        if not write_alive(self.alive_path):
            self.set_status('生存の印を書けません: {}'.format(self.alive_path))
        try:
            st = read_cockpit_status(self.status_path)
            self.cockpit_status = st
            text = cockpit_summary(st)
            if self.head_st.GetLabel() != text:
                self.head_st.SetLabel(text)
                self.head_st.SetForegroundColour(wx.Colour(*(GREEN if st else GRAY)))
                self.head_st.GetParent().Layout()
            self.cockpit_tab.update_status(st)
            self.follow_cockpit_profile(st)
            self.poll_cockpit_overrides()       # 0.1.12
        except Exception as e:
            self.set_status('状態を表示できません: {}'.format(e))

    def follow_cockpit_profile(self, st):
        """0.1.5: コクピットの中 (VR のコンフィグや N キー) でプロファイルが替わったら、上の欄も合わせる。
        保存していない変更があるときは替えず、状態バーとログのタブに知らせるだけ。"""
        cur = os.path.basename(str(st.get('profile_file'))) if st and st.get('profile_file') else None
        last = getattr(self, '_cockpit_profile_seen', None)
        self._cockpit_profile_seen = cur
        if cur is None or cur == last or last is None:
            return                          # 止まっている / 変わっていない / 最初の 1 回 (起動時は __init__ で合わせた)
        if self.model.path and same_profile_file(self.model.path, cur):
            return
        if self.model.dirty:
            msg = 'コクピットのプロファイルが {} に替わりました (保存していない変更があるので、こちらは替えていません)'.format(cur)
            self.set_status(msg)
            self.log_tab.add_note(msg)
            return
        names = list_profile_files()
        if cur not in names:
            return
        self.model.path = None              # fill_profile_choice が今のファイルを優先しないように
        self.fill_profile_choice(select_name=cur)
        self.load_selected(ask=False)
        msg = 'コクピットに合わせてプロファイルを {} にしました'.format(cur)
        self.set_status(msg)
        self.log_tab.add_note(msg)

    def send_setting_live(self, key, value, remove):
        """0.1.12: 窓で変えた設定 1 つを、すぐにコクピットへ送る (コクピットの今のプロファイルを開いているときだけ)。
        コクピットはその場で使うだけで、保存はしない (保存はこの窓の保存ボタン)。"""
        try:
            st = self.cockpit_status
            if st is None or not self.model.path or not same_profile_file(self.model.path, st.get('profile_file')):
                return
            ok, msg = send_cockpit_cmd(self.cmd_path, {'cmd': 'setting', 'file': os.path.basename(self.model.path),
                                                       'key': key, 'value': value, 'remove': bool(remove)})
            if ok:
                self.set_status('コクピットに送りました (その場で使う。保存はまだ): {}'.format(key))
            else:
                self.set_status(msg)
        except Exception as e:
            self.set_status('コクピットに送れません: {}'.format(e))

    def poll_cockpit_overrides(self):
        """0.1.12: コクピットのコンフィグのメニューで変えた値 (users/) を、その場で表に出す。"""
        try:
            changed = self.model.poll_overrides()
        except Exception as e:
            self.set_status('users/ の設定を読めません: {}'.format(e))
            return
        if not changed:
            return
        self.settings_tab.on_model_loaded()
        self.mark_dirty()
        msg = 'コクピットで変えた設定を出しました (保存するとプロファイルに入ります): {}'.format(', '.join(sorted(changed)))
        self.set_status(msg)
        self.log_tab.add_note(msg)

    def send_cmd(self, obj):
        """コクピットへ命令を 1 行足す。結果を状態バーに出す。"""
        ok, msg = send_cockpit_cmd(self.cmd_path, obj)
        self.set_status(msg)
        return ok

    def auto_reload_if_current(self, path):
        """保存したファイルがコクピットの今のプロファイルなら、profile_reload を送る。"""
        try:
            st = self.cockpit_status
            if st is None or not same_profile_file(path, st.get('profile_file')):
                return
            if self.send_cmd({'cmd': 'profile_reload'}):
                msg = '保存したのでコクピットに profile_reload を送りました: {}'.format(os.path.basename(path))
                self.set_status(msg)
                self.log_tab.add_note(msg)
        except Exception as e:
            self.set_status('自動の読み直しに失敗: {}'.format(e))

    def on_page(self, event):
        page = self.nb.GetCurrentPage()      # 0.1.5: プロファイルの欄はどのタブでも出したまま
        if page is self.button_tab:
            try:
                self.button_tab.refresh()       # プロファイルのタブで settings を変えたあとに合わせる
            except Exception as e:
                self.set_status('ボタンの表を作り直せません: {}'.format(e))
        if page is self.panel_tab:
            try:
                self.panel_tab.on_shown()
            except Exception as e:
                self.set_status('見本を描き直せません: {}'.format(e))
        event.Skip()

    # ---- プロファイルの選び ----
    def fill_profile_choice(self, select_name=None):
        names = list_profile_files()
        self.profile_paths = [os.path.join(PROFILE_DIR, n) for n in names]
        labels = list(names)
        if self.model.path and os.path.abspath(os.path.dirname(self.model.path)) != os.path.abspath(PROFILE_DIR):
            self.profile_paths.append(self.model.path)
            labels.append(self.model.path)
        self.ch_profile.Clear()
        for t in labels:
            self.ch_profile.Append(t)
        want = None
        if self.model.path and self.model.path in self.profile_paths:
            want = self.profile_paths.index(self.model.path)
        elif select_name and select_name in names:
            want = names.index(select_name)
        elif names:
            want = 0
        if want is not None:
            self.ch_profile.SetSelection(want)
        else:
            self.set_status('profiles フォルダに *.json がありません: {}'.format(PROFILE_DIR))

    def confirm_discard(self):
        if not self.model.dirty:
            return True
        return wx.MessageBox('保存していない変更があります。捨てますか?', '確認', wx.YES_NO | wx.ICON_QUESTION) == wx.YES

    def load_selected(self, ask=True):
        i = self.ch_profile.GetSelection()
        if i == wx.NOT_FOUND or i >= len(self.profile_paths):
            self.model.path = None
            self.model.data = collections.OrderedDict()
            self.model.dirty = False
            self.after_model_load()
            return
        ok, msg = self.model.load(self.profile_paths[i])
        self.set_status(msg)
        self.after_model_load()

    def after_model_load(self):
        self.update_dirty_label()
        self.settings_tab.on_model_loaded()
        self.button_tab.on_model_loaded()
        self.panel_tab.on_model_loaded()

    def on_choose_profile(self, event):
        if not self.confirm_discard():
            if self.model.path in self.profile_paths:
                self.ch_profile.SetSelection(self.profile_paths.index(self.model.path))
            return
        self.load_selected()
        self.switch_cockpit_to_model()

    def switch_cockpit_to_model(self):
        """0.1.5: 開いたプロファイルを、動いているコクピット (VR 内) でも使う (profiles フォルダのファイルのときだけ)。"""
        if not SWITCH_COCKPIT_ON_CHOOSE or not self.model.path:
            return
        st = self.cockpit_status
        if st is None:
            return
        if os.path.normcase(os.path.abspath(os.path.dirname(self.model.path))) != os.path.normcase(os.path.abspath(PROFILE_DIR)):
            return
        if same_profile_file(self.model.path, st.get('profile_file')):
            return
        name = os.path.basename(self.model.path)
        if self.send_cmd({'cmd': 'profile_load', 'file': name}):
            msg = 'コクピットも {} に切り替えました'.format(name)
            self.set_status(msg)
            self.log_tab.add_note(msg)

    def on_reload(self, event):
        if not self.confirm_discard():
            return
        self.fill_profile_choice()
        self.load_selected()

    def on_save(self, event):
        if not self.model.path:
            self.on_save_as(event)
            return
        ok, msg = self.model.save()
        self.set_status(msg)
        self.update_dirty_label()
        if ok:
            self.auto_reload_if_current(self.model.path)

    def on_save_as(self, event):
        dlg = wx.FileDialog(self, '別名で保存', defaultDir=PROFILE_DIR, defaultFile=os.path.basename(self.model.path or 'new_profile.json'),
                            wildcard='プロファイル (*.json)|*.json', style=wx.FD_SAVE | wx.FD_OVERWRITE_PROMPT)
        try:
            if dlg.ShowModal() != wx.ID_OK:
                return
            path = dlg.GetPath()
        finally:
            dlg.Destroy()
        ok, msg = self.model.save(path)
        self.set_status(msg)
        if ok:
            self.fill_profile_choice()
            self.auto_reload_if_current(self.model.path)
        self.update_dirty_label()

    def on_close(self, event):
        if self.model.dirty and event.CanVeto():
            if wx.MessageBox('保存していない変更があります。捨てて閉じますか?', '確認', wx.YES_NO | wx.ICON_QUESTION) != wx.YES:
                event.Veto()
                return
        try:
            if event.CanVeto():
                # 窓を閉じる前に、コクピットが動いていれば 3 択で聞く (今の状態を読み直して決める)
                if read_cockpit_status(self.status_path) is not None:
                    choice = ask_close_choice(self)
                    if choice == 'cancel':
                        event.Veto()
                        return
                    if choice == 'quit':
                        self.send_cmd({'cmd': 'quit'})
        except Exception as e:
            self.set_status('閉じる前の確認に失敗: {}'.format(e))
        try:
            self.tick_timer.Stop()
        except Exception:
            pass
        self.log_tab.stop()
        clear_alive(self.alive_path)
        event.Skip()


def parse_args(argv):
    """コマンドラインを読む。返り値 = argparse の Namespace (profile, log, status, cmd, alive)。知らない引数は無視する。"""
    import argparse
    ap = argparse.ArgumentParser(add_help=False)
    ap.add_argument('--profile', default=None)
    ap.add_argument('--log', default=None)
    ap.add_argument('--status', default=STATUS_PATH)
    ap.add_argument('--cmd', default=CMD_PATH)
    ap.add_argument('--alive', default=ALIVE_PATH)
    ap.add_argument('profile_pos', nargs='?', default=None)     # 古い書き方: ファイル名だけ
    try:
        ns, _unknown = ap.parse_known_args(list(argv[1:]))
    except SystemExit:
        ns = ap.parse_args([])      # 引数が壊れていたときは既定で起動する
    if ns.profile is None:
        ns.profile = ns.profile_pos
    return ns


def run(argv=None):
    argv = sys.argv if argv is None else argv
    args = parse_args(argv)
    app = wx.App(False)
    checker = None
    try:
        checker = wx.SingleInstanceChecker('VCConsole-{}'.format(os.environ.get('USERNAME') or os.environ.get('USER') or 'user'))
        if checker.IsAnotherRunning():
            return      # もう動いている。何も言わずに終わる
    except Exception:
        checker = None  # 調べられないときは、そのまま起動する
    frame = MainFrame(first_profile=args.profile, log_path=args.log, status_path=args.status,
                      cmd_path=args.cmd, alive_path=args.alive)
    frame.Show(True)
    app.MainLoop()
    del checker


if __name__ == '__main__':
    # python vc_gui.py で起動したときも steam_vr_wheel を読めるように、親フォルダを探す道に足す
    _parent = os.path.dirname(PACKAGE_DIR)
    if _parent not in sys.path:
        sys.path.insert(0, _parent)
    run()
