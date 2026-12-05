# _joystick.py の説明 (後でこのファイルを触る人 / 他の LLM・チャット向け)

`steam_vr_wheel/_joystick.py` の先頭の説明 (docstring) から、2026-12-05 に移したもの。動作環境の決まり (Python 3.5・pyopenvr の版・
vJoy への出し方・[CONFIG]) は、今も _joystick.py の先頭にある。版を上げたら、変更をここの「版ごとの変更」に書き足す。

```text
  コンソールのキー (DEBUG_KEYMAP で変えられる。中身は Joystick.debug_command('名前') なので、キー以外からも呼べる):
    - C : 左手首のピボット計測 (スロットルが手首の回転で動かないようにする) → throttle_pivot.json に保存
    - H : 今の頭の位置を HUD 奥行き表示の「基準の目の位置」にする (このセッションだけ。値が表示される)
    - F : HUD の見せ方を 'fakefar' (通常) → 'far' (最高の見え方) → 'plate' (互換) の順に切り替える (このセッションだけ)
          プログラムからは hud.set_mode('fakefar' / 'far' / 'plate')、hud.get_mode()
    - S : HUD の統計 (描き直しが間に合っているか) を 5 秒ごとに表示 / やめる
    - D : 頭の姿勢の届き方を 3 秒測る (届く回数 / ドライバーの速度 / 先読みが効いているか)
    - T : 'fakefar' のずらしの予測を「次に合成される画面が光る時刻」/「常に一定時間先」で切り替え (HUD_LATE_SHIFT_VSYNC_TARGET)
    - V : 'fakefar' のずらしの切り替えを、絵のコピー完了から 0/1/2/3 vsync 後に (HUD_LATE_SHIFT_SWITCH_VSYNC)
    - [ / ] : 頭の位置の予測に足す時間を -2ms / +2ms (HUD_DEPTH_PREDICT_EXTRA_SEC)。\\ で 0 に戻す
    - P / O : (調査用) スティックの数値の段を出す / 隠す、[DPAD] の1行ログを出す / 止める
    - G : (検証用) 位置の計算を別スレッドで: 切 → 姿勢だけ → 全部 (写し方・拡大縮小・ずらしも) (HUD_POSE_THREAD)
    - K / X / J : (HUD 揺れ調査用 JIT1) ずらしの入/切、絵の描き直しを絞る、調査用 CSV の記録 (下の版の説明を参照)
    - I : (入力の仮想化) 出力のバスの今の状態をコンソールに 1 回出す (コマンド 'bus_status')
    - R : (入力の仮想化) トリガーの確かめ用の仮の割り当て なし → 引き切りだけ → 半押しと引き切り (コマンド 'trigger_test')
    - N : (入力の仮想化) profiles/ の中の次のプロファイルに切り替える (コマンド 'input_profile_next')
    - L : HUD のデバッグログを 普通 → 大きく → 隠す (コマンド 'hud_log_cycle')。ほかに 'hud_log_toggle' / 'hud_log_clear' / 'version' (キーなし)
  システム名とバージョン: APP_NAME ('SteamVR Virtual Cockpit') / APP_VERSION / APP_BASE_VERSION。
    起動時にコンソールへ表示。HUD は起動時に中央へ大きく出して消え (HUD_SPLASH_*、コマンド 'version' で出し直す)、
    通知の段 (Bマーク) の数段上 = HUD の右上の端に 'V0.1.5' の形で、右揃えで常に出す (HUD_VERSION_*)。変更を配るたびに APP_VERSION を上げること。
  0.1.5-DPAD1 (Q29-3 調査用、マージしない): 通知の段の下に、左右のサムスティックの生の値と VirtualDPad の判定の中身を
    出す段を足した (DPAD_DEBUG_*、P キー = コマンド 'dpad_debug' で出す / 隠す)。方向が変わるたびに [DPAD] の1行をログに出す。
  0.1.5-DPAD2: 数値の段をフォント確認 (アイコン) の段より上に移した。
  0.1.5-DPAD2-AC: 上に HUD 視認性の AC 風テスト (design/hud_readability/test_ac_look/hud_look_ac_test.patch:
    ミント色・不透明度 0.85・にじみ 5px/0.35・ぼかし 0.3、*_mint.png) を重ねたテスト版。
  0.1.5-DPAD3-AC: 左の操作インジケーターの十字キーアイコン (HUD_POV_FILE) だけ元の cross_pov_aa.png に戻した。
  0.1.5-DPAD3-AC-JIT1 (HUD 揺れ調査用): 実機でその場で切り替えて試すキーを足した。
    O = [DPAD] の1行ログを出す / 止める (DPAD_DEBUG_LOG)。P (数値の段) と合わせて切ると、スティックのログが消える。
    K = HUD_LATE_SHIFT (ずらし) を入 / 切。
    X = 'fakefar' の絵の描き直しを 通常 → 240 → 120 → 80 → 60 → 40 → 20 → 10 → 5 → 1回/秒 → 通常 に絞る (HUD_TEXTURE_FREEZE_HZ)。
        ずらしは今まで通り約 650回/秒。絞って高負荷でも揺れが消えれば「絵とずらしの切り替えのずれ」が原因と分かる。
        絞っている間は前後の動き (拡大縮小) と回転が遅れて見えるが、それは正常 (調べたいのは上下左右の小さな跳び)。
    J = 調査用 CSV (HUD_JITTER_CSV_*) の記録を始める / 止める。1行 = 1つの出来事 (submit / switch / shift)。
        列: t_ms (記録開始からの時刻), event, vsync (SteamVR の vsync 番号),
            pose_age_ms (submit: 頭の位置を読んでから渡し終わるまで), gpu_wait_ms (submit: GPU 待ち),
            since_submit_ms (switch: 渡してからずらしの基準が切り替わるまで),
            ref_x_mm / ref_y_mm (その絵を作った目), eye_x_mm / eye_y_mm (shift: 予測した目), dx_mm / dy_mm (shift: ずらし量),
            lead_ms (shift: 予測の先読み)。目の位置は seated の座標 (両目の真ん中)。
  0.1.6: 上の DPAD1～JIT1 (調査用の段とキー、AC風の見た目) をまとめて master に入れた。十字キーのアイコンもミント版
    (cross_pov_aa_mint.png) にして、ほかの HUD の色とそろえた。*_mint.png は make_mint_png.py (リポジトリの一番上。steam_vr_wheel の1つ上で実行) で作ったもの。
    デバッグのキーと CSV の仕様は docs/デバッグ機能.md にもまとめてある。
  0.1.7: 通知の段に現在時刻 (時:分:秒、PC の時計) の段を足した (HUD_CLOCK_*)。動画や CSV と見比べるため。
  0.1.8: X キーの段階に 240 / 120 / 80 / 60 / 40 / 20 回/秒を足した (HUD_TEXTURE_FREEZE_STEPS)。
  0.1.9 (検証用): G キー = 頭の位置の計算を別スレッドに分ける (HUD_POSE_THREAD)。入にすると 'hud_pose' スレッドが
    約 1ms ごとに「絵用の予測」と「ずらし用の予測」を計算して変数に入れ、描くときとずらすときはその最新の値を代入するだけになる。
    切 (既定) は今まで通り、描く直前とずらす直前にそれぞれ自分で読む。
  0.1.11 (検証用): G キーを 切 → 姿勢だけ → 全部 → 切 の3段に。'全部' (HUD_POSE_THREAD = 'full') では別スレッドが
    頭の姿勢の予測に加えて、目の位置・絵の写し方 (視差と拡大縮小) の計算と、ずらし量の計算・オーバーレイの移動まで行う。
    描く側 (OpenGL) は代入された写し方を読んで描くだけ、ずらしの基準の切り替え (コピー完了のフェンス) だけは描く側に残る
    (別スレッドは次の計算 (約 1ms 以内) で新しい基準を使う)。別スレッドの値が古ければ (HUD_POSE_THREAD_MAX_AGE_SEC) 描く側が自分で計算する。
  0.1.12 (デバッグ用): 時計の段を 0.1 秒まで出す (HUD_CLOCK_TENTHS、動画と CSV を合わせるため。普段使いでは False)。
    調査用 CSV に PC の時計の列 'clock' (時:分:秒.ミリ秒) を足した。
  0.1.13 (検証用): B キー = 基準の目で描く (HUD_FIXED_REF)。'fakefar' の絵を、今の頭の位置ではなく基準の目 E0
    (= SACC の設計どおりの見え方。HUD_DEPTH_EYE_OFFSET) から見た形で描き、頭の動きはすべてずらし (上下左右 + 前後) で直す。
    絵の中身 (計器・数字) はこれまでどおり更新するが、絵に焼き込む頭の位置が変わらないので、絵が届くたびの跳びが出ない (はず)。
    2026-10-17 の実機 (GPU 待ちが約 100ms の VRSNS) で、絵の描き直しのたびに HUD が跳ぶことがわかったため。
    U キー = 基準の十字線 (HUD_DEBUG_CROSSHAIR): 基準の目の真正面 (20m 先に見える HUD の中心) に十字を描く。
    HUD のログを短くする (HUD_LOG_SHORTEN: 括弧の中の説明を省く。コンソールには全文が残る)。折り返しは 6 行まで。
  0.1.14: HUD の中心の位置を選べるようにした (HUD_CENTER)。'low' (既定) = 今まで通り HUD_PLATE_POS (目より下。
    フラットのゲームの画面にかぶりにくい) / 'eye' = 窓の中心を基準の目の真正面に (SACC と同じ。VR 向け)。
    Y キーで切り替え、, / . キーで今の位置を上下に微調整 (このセッションだけ。固定する値をコンソールに出す)。
    ログを HUD の窓で切り抜かない (HUD_LOG_CLIP = False。遠くに見せる処理はそのまま)。置き場所は HUD_LOG_OFFSET_PX で動かせる。
    (遠いオーバーレイ (板) の端では、ログも HUD と同じく切れる。全天周に HUD を出すときに一緒に直す予定 = 今は仕様)
  0.1.15: 十字線を HUD の中心 (窓の中心。'low' なら下げた位置、'eye' なら目の真正面と同じ点) に、HUD と同じ色で描く。
    今のデザインが中心のまわりにどれだけまとまっているかを見るため。
  0.1.16: 「HUD の中心」を、窓の中心ではなく、ふだん見える部品 (操作インジゲータ・ログ・通知の段) をまとめた四角の真ん中にした
    (HUD_CENTER_CORE_SKIP の段 = デバッグ用・文字テスト用の段は数えない)。部品の置き場所と見え方は変わらない。
    十字線 ('center') と、HUD_CENTER = 'eye' で目の真正面に合わせる点がここになる。
  0.1.17: 窓 (板) を HUD の中心 (十字線) を真ん中にした左右上下対称の大きさにした (HUD_PLATE_CENTER_ON_CORE)。
    部品の置き場所と見え方は変わらず、窓の枠だけが十字線のまわりに対称に広がる (テクスチャは少し大きくなる)。
    立体視のずれの分の余白 (左右) はそのまま足す。
  0.1.18: 窓は 0.1.16 の大きさに戻した (HUD_PLATE_CENTER_ON_CORE = False が既定)。十字線は窓の真ん中 (HUD_DEBUG_CROSSHAIR_AT = 'window')。
    部品のまとまりの真ん中に出すなら 'center'。
  0.1.19: 入力の仮想化の層の段階 1。vJoy への出力を InputBus (出力のバス) 経由にした。動きは変えていない。
    Joystick.__init__ が self.device を InputBus に差し替える (INPUT_BUS_ENABLED = False で 0.1.18 までの直接書き込みに戻る)。
    InputBus は、ボタンを入力経路 (source) ごとに持って OR でまとめ、ボタン・軸・POV を値が変わったときだけ vJoy に書く
    (INPUT_BUS_REFRESH_SEC ごとに全部を書き直す)。_virtualpad.py は変えていない (source を付けない書き込みは 'main' 経路になる)。
    十字キーの 19〜22 番だけ 'dpad' 経路にした。確かめるコマンドは 'bus_status' (I キー)。
    計画の全体は非公開の作業メモにある (段階 2 = 生の入力の付け替え、段階 3 = トリガーの状態機械)。
  0.1.20: 実機で十字キー・トリガー・右スティックの選択がおかしいという報告 (0.1.19) の切り分け用。
    INPUT_BUS_SKIP_SAME = False で、バスを通したまま、0.1.18 までと同じく呼ばれるたびに vJoy へ書く (同じ値も省かない)。
    True (既定) は 0.1.19 と同じ。比べ方: INPUT_BUS_ENABLED = False (バスなし) / SKIP_SAME = False / True の 3 つ。
    bus_status (I キー) に、vJoy への書き込みが失敗した回数と最後の失敗を足した。
  0.1.21: 入力の仮想化の段階 2a。十字キー以外の生の入力を InputLayer (生の入力 → 名前つきの入力 → 割り当て → 命令 → バス) に通す。
    動きは変えていない (割り当ての既定値 DEFAULT_INPUT_BINDINGS が _virtualpad.py の BUTTONS と同じ出力を作る)。
    VirtualPad (_virtualpad.py) の vJoy への書き込み (ボタン・トリガーの軸 SL0 / SL1・触れた 31 / 32) は使わなくなった。
    INPUT_BINDINGS_ENABLED = False で 0.1.20 の道 (VirtualPad が書く) に戻る。bus_status (I キー) に名前つきの入力の状態を足した。
    十字キー (VirtualDPad) は段階 2b でここへ移す (今は 'dpad' 経路で直接バスへ)。
  0.1.22: 入力の仮想化の段階 2b。十字キー (右スティックの方向 → POV か 19〜22 番) も InputLayer に通す。動きは変えていない。
    名前つきの入力 'right.stick_dir' (VirtualDPad の方向 1〜9、5 = 中立) と 'left.pov_mode' (POV で出すか) を作り、
    命令 'vjoy_dpad' が出す。方向の判定 (VirtualDPad、3 回平均とヒステリシス) とモードの判定は 0.1.21 と同じ所で行う。
  0.1.23: 入力の仮想化の段階 3。トリガーの状態機械 TriggerState (半押し・引き切り・解除の 3 つのしきい値とロック) を足した。
    名前つきの入力 '<手>.trigger_half' / '<手>.trigger_full' を作る。**まだ何にも割り当てていないので、ゲームへの出力は変わらない**
    (ボタン 1 / 9 は今までどおり SteamVR の「押した」、軸 SL0 / SL1 は生の値。割り当てへの付け替えは段階 4)。
    確かめ方: 'trigger_test' (R キー) で、引き切りだけ / 半押しと引き切りの両方 に仮の割り当て (ログに出すだけ) を付け、
    成り立った操作を [TRG] の行でコンソールと HUD のログに出す。しきい値は TRIGGER_HALF / TRIGGER_FULL / TRIGGER_RELEASE。
  0.1.24: 入力の仮想化の段階 4。トリガーのボタン (左 1 番 / 右 9 番) を、SteamVR の「押した」ではなく、
    アナログの値の引き切り ('<手>.trigger_full'、TRIGGER_FULL 以上で押す、TRIGGER_RELEASE 以下で離す) から出す。
    **ここでゲームへの出力が変わる** (押したと見なす深さが SteamVR まかせから TRIGGER_FULL に)。
    TRIGGER_BUTTON_FROM = 'steamvr' で 0.1.23 までの出し方に戻る。軸 SL0 / SL1 と触れた 31 / 32 は今までどおり
    (どちらも割り当て経由。SL0 / SL1 はスロットル B モードを作るときに、31 / 32 は使い道が決まったときに割り当てを変える)。
    R キーの「半押しと引き切り」は、半押しに仮の割り当てを付けるので、その間はロックで 1 / 9 番が出なくなる (GEAR を選んでいる間と同じ動き)。
  0.1.25: 入力の仮想化の段階 5。割り当てとトリガーの設定を、プロファイルの JSON (steam_vr_wheel/profiles/*.json) から読む。
    起動時は INPUT_PROFILE_FILE を読む。N キー ('input_profile_next') で profiles/ の中の次のファイルに切り替える。
    JSON が無い・壊れている・形が違うときは、警告を出してコードの既定値 (0.1.24 と同じ) で動く。
    同梱: profiles/default.json (0.1.24 と同じ割り当てを全部 JSON で書いたもの) と
    profiles/test_half_a.json (確かめ用: 半押しを A ボタンと同じ番号 (左 17 / 右 18) に出す)。形は下の「■ プロファイル JSON」。
  0.1.26: トリガーの半押しと引き切りの違いを分かりやすくする 3 つ (どれも設定で切れる。決まりは TriggerState の上の説明):
    (1) 振動: 半押しが成り立ったときに 1 回震える (TRIGGER_HAPTIC / 'input.trigger_haptic')。
    (2) HUD: トリガーを引いている間、通知の段に 'L HALF+ R ----' のような区間の段を出す (TRIGGER_HUD、段の id 'dbg_trg')。
    (3) 二段: ロックを外し、半押しと引き切りの両方を成り立たせる (0.1.26 では TRIGGER_LOCK。0.1.28 から TRIGGER_MODE)。
    同梱に profiles/test_two_stage.json (半押し = 17 / 18、二段) を足した。ロックありの動きは 0.1.25 と同じ。
  0.1.27: トリガーの振動を強く (1 回のパルスを最大の 3999 に、TRIGGER_HAPTIC_PULSES = 4 回続けて出す)。
  0.1.28: 二段を 2 種類に。TRIGGER_LOCK / 'input.trigger_lock' をやめて TRIGGER_MODE / 'input.trigger_mode' にした:
    'lock' (今までのロック) / 'both' (0.1.26 の二段。半押しを押したまま引き切りも) / 'switch' (切り替わる二段。引き切ると半押しを離す)。
    二段では、引き切りたいときに半押しが先に一瞬出るのを避けるため、半押しは TRIGGER_HALF_DELAY_SEC (0.15 秒) 半押しの区間に
    とどまってから出す。その前に引き切りの区間に入ったら、その引きでは半押しを出さない。待ちの間に戻したら、半押しを短く
    (TRIGGER_TAP_HOLD_SEC) 出す (軽く叩いたときも半押しとして効くように)。同梱に profiles/test_switch.json を足した。
  (0.1.29〜0.1.41 のパネルの変更は、PanelState・InputLayer のパネルの命令・PanelOverlay の節の説明に書いてある)
  0.1.42: ブレーキとクルーズとスロットル B モード (DriveAssist。決まりはその節の説明)。パネルの項目の命令に 'brake' と 'cruise' を足した。
    ブレーキ: BRAKE の項目 ("command": "brake") を選んでいる間だけ、そのパネルの側のトリガーのアナログ値がブレーキになる。
    方式 'brake.method' = 'pseudo' (スロットルの出力から引く。0 未満にしない) / 'axis' (軸に出す) / 'button' (ボタン)。
    クルーズ: CRUISE の項目 ("command": "cruise") は選んだだけでは何もせず、トリガーのダブルクリックで入る / 切る。
    その項目へスティックを 2 回倒すと、標準 (入ったときの値を保つ) とセンター (50%、HUD は CRUISE C) を切り替える。
    スロットル B モード ('throttle.mode' = 'B'): アクセルを SL0、ブレーキを SL1 に出す (ゲームパッド向け)。
    HUD: Bマークの段を MNVR と BRAKE の 2 つの部品にした (どちらも黄色 HUD_BMARK_COLOR、別々に出る)。
    MNVR はパネルの項目に "hud": "mnvr" と書いたボタンを押している間だけ出る (左パネルが無いプロファイルでは 0.1.41 までと同じく左のアプリメニュー)。
    通知の段の部品に 'on' (その信号の間だけ見せる。場所は空けておく) を足した。
    パネルの実行のログに、vJoy へ何を出すか (ボタン何番を押す / 離す、出さない) を書くようにした。
    PC の画面の窓 VC コンソール (vc_gui.py) を足した。VC_GUI_AUTOSTART で起動時に別のプロセスとして開く。ログは VC_LOG_FILE に書く。
  0.1.43: 実機確認 (2026-11-22) の 4 点。
    (1) クルーズ中もスロットルをつかめば一時的に加減速できる ('cruise.adjust' = 'temporary'。離すとクルーズの値に戻る)。
        'set' = 離したところを新しいクルーズの値にする / 'locked' = 0.1.42 と同じ (動かしても変わらない)。
    (2) 項目の "latch": false = スティックを中央に戻すと選びが消え、その前に選んでいた項目へ戻る (右パネルの TGT など)。
        パネル全体の "latch": false も書ける (既定 true = 01 の 3.1 のラッチ式)。
    (3) コンフィグモード (ConfigMode。決まりはその節の説明): 両スティックを上に CONFIG_GESTURE_SEC 倒したままで出入りする。
        左 = コンフィグメニュー (プログラムが持つ 8 項目固定のパネル)、右 = 選んだ設定の値を変える補助。ゲームへの出力は止める。
        パネルの項目の命令 'config' でも入れる。変えた値は users/ のファイルに自動で保存し、次からも使う。
    (4) 01 の 3.4: 左スティックを倒している間は、右パネルを動かさない (RIGHT_PANEL_BLOCKED_BY_LEFT)。
  0.1.44: VC コンソール (vc_gui.py) を表の窓にする (実機確認 2026-11-23)。
    本体は VC_STATUS_FILE に今の状態 (版・読んでいるプロファイル・一覧・コンフィグ中か) を書き、VC_CMD_FILE の命令を読む
    (プロファイルの切り替え・読み直し・デバッグコマンド・コンソールの窓を出す / 隠す・終了)。
    VC_HIDE_CONSOLE なら、起動が済んで VC コンソールが生きている (VC_GUI_ALIVE_FILE が新しい) 間、黒いコンソールの窓を隠す。
    VC コンソールが閉じたら (印が古くなったら) コンソールの窓を出し直す (操作の手段を無くさないため)。
  0.1.45: 実機確認 (2026-11-23) のあと。
    (1) コンフィグのルートの 1 番 = GAME (ゲームに戻る)。下の階層の 1 番は今までどおり「戻る」。
    (2) コンフィグのパネルの実行 = 倒しきって素早く戻す (CONFIG_EXEC = 'flick'、VRChat のアクションメニュー風) か、左トリガーの半押し。
        倒したままでは何も起きない ('hold' = 0.1.44 までの「倒したまま 0.25 秒」)。
    (3) コンソールのキー (ショートカット) は既定で無効 (DEBUG_KEYS_ENABLED / users/vc_user.json の 'debug.keys' / コンフィグの LOG ▸ KEYS)。
    (4) アンチデッドゾーン: 'stick.anti_deadzone_x/y/z'、'throttle.anti_deadzone'、'stick.adz_buffer' (ゲーム側のデッドゾーンを打ち消す)。
        コンフィグの STICK ▸ で変えられる。
    (5) 入力の名前 left.x / left.y / right.a / right.b (ABXY。それぞれ left.a / left.menu / right.a / right.menu の別名)。
        スティックの押し込みの区画ボタンの番号を args の "buttons" で変えられる。ボタンの番号を確かめる [BTN] のログ (LOG ▸ BTN LOG)。
    (6) 十字キーは既定で POV だけ (十字キーモードでないときのボタン 19〜22 は出さない)。プロファイルの 'dpad.buttons' でボタンも出せる。
    (7) VC コンソールの生存の印を 1〜2 回読めなくても、コンソールの窓を出さない (点滅の直し)。
  0.1.46: 操作系のひとくくりの最後 (2026-11-24)。
    (1) パネルの文字にパッドのボタンの印。ラベルに {A} / {LB} / {btn:A} と書く (案 1) か、項目の vJoy のボタン番号から自動 (案 2)。
        自動の対応は 'panel.glyph_map' (既定 = DirectInput の Xbox の並び 1=A … 10=RS)、出す側は 'panel.glyph_side' (left / right / off)。
        項目の "glyph": false で出さない、"glyph": "LB" で決めて出す。十字キーの印は出さない。
    (2) input.unbind は「既定の割り当て」だけを外す。プロファイルの input.bindings に書いた行は外さない
        (unbind ["right.a"] + bindings の right.a の行 = A ボタンの出力を差し替え)。0.1.45 までは書いた行も一緒に消えていた。
    (3) HUD のデバッグ用の段 (トリガーの区間・パネルの階層・フォントの確かめ・DPAD の数値) と [DPAD] のログを既定で出さない。
        段の場所は今までどおり取るので、窓の大きさ・十字・パネルの置き場所は変わらない。HUD_DEBUG_ROWS / コマンド 'hud_debug_rows'
        (コンフィグの LOG ▸ HUD DBG) で出す。
  0.1.47: AC8 での試験の結果から (2026-11-26)。
    (1) 命令 'key': パネルの項目や割り当てから、キーボードのキーを押す (SendInput、スキャンコード。KEY_SCANCODES / 'sc:0x1E')。
        AC8 の武器の直接選択が HOTAS に割り当てられていないため。"args": {"key": "1"} か {"keys": ["LSHIFT", "1"]}。
    (2) デッドゾーン 'stick.deadzone_x/y/z' (中央付近を 0 にして残りを引き伸ばす。アンチデッドゾーンの前にかける)。コンフィグの STICK ▸ DEADZONE ▸ DZ ROLL / PITCH / YAW。
    (3) 命令 'view': 実行している間、頭の向きを vJoy の RX / RY に出す (視点の移動)。基準は 'view.ref' = hud (HUD の中心) / room (ルームの正面)、
        コンフィグの POSITION ▸ VIEW REF。'throttle.rxry_output' = false でスロットルの RX / RY を出さない。
    (4) 'throttle.accel_threshold' = 約 80% で止まったスロットルを黄色の領域へ押し込むのに要る速さ (THROTTLE_ACCEL_THRESHOLD の上書き)。
    (5) HUD の上下・中心・RECENTER (基準の目) を users/vc_user.json の 'hud.position' に保存し、次の起動で戻す。POSITION ▸ POS RESET で消す。
    (6) 前回最後に使ったプロファイルを起動時に読む ('profile.last'、INPUT_PROFILE_CONTINUE_LAST)。
    (7) パネルの見た目: 丸い線を消し (PANEL_RINGS)、境目の斜線の両端を削る (PANEL_DIVIDER_TRIM)。選んでいる扇形は暗い緑。
        背景の形を 'panel.bg_shape' = circle (既定) / square / none で選ぶ。
  0.1.48: VIEW の項目のダブルクリック (2026-11-29)。
    (1) VIEW (命令 'view') の項目を panel.double_click_sec 以内に 2 回実行すると (トリガーで実行する項目なら半押しを 2 回、
        スティックで実行する項目なら 2 回倒す)、VIEW を止めて項目の "double" を押す (既定 = vJoy ボタン VIEW_DOUBLE_BUTTON = 10)。
        押している間 (半押し / 倒したまま) は押し続け (長押しできる)、その間 RX / RY は中央。1 回目はいつもの VIEW。
        理由 (ユーザー): VIEW の機能を作る前は、VIEW のパネルにゲームの視点変更のボタンを割り振っていた。それが無いと、
        ゲーム側で不意に視点が変わったときに戻せない。"double": {"command": "key", "args": {"key": "V"}} でキーにもできる。
        "double": null で使わない (0.1.47 と同じ)。
    (2) 'cruise.double_click_sec' を 'panel.double_click_sec' に改名 (クルーズのダブルクリックと VIEW で同じ値を使う)。
        古い名前もそのまま読む (ログに 1 行出す)。
  0.1.49: 出力ランプ (2026-11-29)。
    (1) 'stick.ramp_min_x/y' と 'stick.ramp_max_x/y' (ロールとピッチ)。Steam の入力の設定の「出力ランプ」の最小値 / 最大値にならう
        (ユーザーが見せた AC8 の設定の記事)。最小値 = 中央からこの量までの倒しは 0 (ドリフト対策)、最大値 = この量まで倒すと出力が端になる
        (倒す距離を短くする)。間はまっすぐ。かける順: デッドゾーン → 出力ランプ → アンチデッドゾーン。既定 0 / 1 = かけない。
        コンフィグの STICK ▸ DEADZONE ▸ RAMP ▸ RMIN ROLL / RMIN PITCH / RMAX ROLL / RMAX PITCH。
    (2) デッドゾーン・出力ランプ・アンチデッドゾーンは、どれも軸ごとに別々にかける (ロールの値はピッチの倒し方によらない)。
  0.1.50: 操縦桿の角度の範囲を設定に (2026-11-29、ユーザーの指示)。
    'stick.max_angle_x/y/z' (ロール / ピッチ / ヨー、度、既定 60)。この角度まで傾けると出力が端になる (Steam の Dead Zone Outer と同じ働き)。
    0.1.49 までは Joystick の属性 max_angle_* で、プロファイルからは変えられなかった。コンフィグの STICK ▸ DEADZONE ▸ ANGLE。
  0.1.51: VIEW のダブルクリックで押すものをプロファイルの設定にも (2026-11-29、ユーザーの案。VC コンソールの項目の欄が見えなかったため)。
    'view.double' = button (既定) / key / off、'view.double_button' (vJoy ボタン、既定 10)、'view.double_key' (KEY_SCANCODES の名前、既定 V)。
    パネルの項目に "double" を書いたときは、そちらが優先 (その項目だけ変える)。
  0.1.52: 分割の前の追加 (2026-12-01、ユーザーの指示)。
    (1) パネルの背景の濃さ 'panel.bg_alpha' (0〜1、既定 0.43 = 0.1.51 までと同じ。1 = 透けない)。背景の形 'panel.bg_shape' もコンフィグから。
    (2) パネルの傾き 'panel.tilt_deg' (度、既定 0。プラスで上の端が奥へ倒れる = 斜面を見上げる形。パネルの中心を軸に回す)、
        左右のパネルの中心と HUD の中心の横の距離 'panel.side_offset_m' と、HUD の窓の下の端とパネルの上の端の間 'panel.below_gap_m' [m]。
    (3) スロットルの感度 'throttle.sensitivity' (0.1.51 までは Throttle の中の 1.4 で固定)。
        クルーズ中につかんだときの稼働距離を何 % 短くするか 'cruise.travel_cut' (標準) / 'cruise.travel_cut_center' (C クルーズ)
        (0〜90、既定 0)。感度 = throttle.sensitivity ÷ (1 − 割合)。感度が変わるときはつかみ直しにして、出力を跳ばさない。
    (4) コンフィグのメニューを整理した: THROTTLE ▸ BRAKE / CRUISE、POSITION ▸ HUD / PANEL、STICK ▸ ADZ / DEADZONE / RAMP / ANGLE
        (docs/コンフィグモード.md の表)。ADZ THR は THROTTLE へ。
  0.1.53: パネルの実行の閾値 (2026-12-02、連絡箱 #145/018 = 旧 #154/006)。右パネルの倒し実行に 'threshold' (T を越えたら実行、
    T − 幅 を下回ったら再装填)、滑り込みでの実行は別の選択肢。コンフィグの flick は 0.80 まで倒して 0.75 未満に戻せば実行。選んだ扇形の外側を直線に。
  0.1.54: 0.1.53 の定数を設定に (2026-12-02、ユーザーの試用から)。'panel.tilt_exec' / 'panel.tilt_exec_min' / 'panel.rearm_margin' /
    'panel.slide_exec' / 'config.flick_min' / 'config.flick_back' (コンフィグの STICK ▸ PNL EXEC)、選んだ扇形の辺 'panel.select_shape'
    (POSITION ▸ PANEL ▸ SEL SHAPE。'straight' は内側の辺も直線にした)。
  0.1.55: 設定の即時反映と追加 (2026-12-03、ユーザーの試用から)。
    (1) VC コンソールで変えた設定を、その場でコクピットが使う (命令 'setting'。保存はしない。VC コンソールの保存ボタンでプロファイルに入る)。
        逆向き (コクピットで変えた値を VC コンソールがその場で出す) は VC コンソール 0.1.12 の側 (users/ のファイルを見る)。
    (2) HUD MODE をプロファイルごとに: プロファイルの 'hud.mode' → users/vc_user.json の 'hud.mode' → HUD_DEPTH_MODE の順。
        コンフィグの HUD MODE は、今のプロファイルの users/profiles/<名前>.json に保存する (0.1.54 までは全体の vc_user.json)。
    (3) 設定に: 'panel.stick_deadzone' / 'panel.stick_release' (選び始めと戻り)、'config.exec' (flick / hold)、
        'config.flick_return_sec'、'panel.select_alpha' (選んだ扇形の濃さ)。コンフィグの STICK ▸ PNL EXEC ▸ PNL SEL ほか。
  0.1.56: HUD の位置 ('hud.position' = 中心 EYE / LOW、上下の微調整、RECENTER の基準の目) をプロファイルごとに保存する
    (2026-12-03、ユーザーの依頼)。保存先は users/profiles/<名前>.json。プロファイルに無ければ users/vc_user.json (0.1.55 までの保存)、
    それも無ければ [CONFIG] の値。プロファイルを切り替えると、そのプロファイルの位置に合わせる。POS RESET は今のプロファイルの保存を消す。
  0.1.57: コンフィグモードの間も VC コンソールの命令を読む (ユーザーの試用 2026-12-03「コンフィグモードの時に GUI で変更すると
    適応されないときがある」)。原因: VcLink.frame をスロットルの入力の中で呼んでいたので、CONFIG_HOLD_AXES で軸を止めている間は
    命令が読まれず、コンフィグを出るまで待たされていた。update の頭で毎フレーム呼ぶようにした。
    あわせて、コンフィグ中に VC コンソールで値が変わったら、右の補助のパネル (今の値の表示) を作り直す。
  0.1.58: 右パネルの 'threshold' で「滑り込みで実行」(panel.slide_exec) をオンにしたとき、実行されたりされなかったりした
    (ユーザーの試用 2026-12-03)。原因: 滑り込んだ先でも倒し量が T (panel.tilt_exec_min) 以上になるまで実行を待っていたので、
    スティックを回す途中で倒し量が T 未満 (T − 幅 以上) のまま隣へ移ると実行されなかった。装填が外れている (T − 幅 より外にいる)
    ときは、選びが変わった時点で実行するようにした。装填済みのとき (最初に倒す・再装填の後) は今までどおり T を越えた瞬間。
  0.1.59: 同じく滑り込みで、TGT / RDR / GEAR を往復すると効かなくなった (ユーザーの試用 2026-12-03)。原因: 「前の項目」を
    「最後に実行した項目」で覚えていたので、実行しない項目 (GEAR = トリガーで実行) を通って元の項目へ戻ると、選びが変わったと
    みなされなかった。装填が外れている間は「最後に選んでいた項目」を毎フレーム覚え、それと違う項目に入ったら実行する。
  0.1.60: HUD の配置を作り直した (配置表 2026-12-03、ユーザーが Blender の土台で組んだもの)。HUD_LAYOUT = 'table' (既定):
    基準点 = 窓 (覗く枠。FAR の切り取りの基準) の中心 = 十字線。窓は基準点のまわりで上下左右とも対称 (ユーザーの前提)。大きさは
    窓の大きさは HUD_WINDOW_SCALE (全体) と HUD_WINDOW_WIDTH_SCALE (横) で、部品と余白が入るまで広げる。部品の中心は HUD_PART_POS_DEG (基準の目から見た 水平角, 垂直角 [度])。
    cfg の段と版の表記は配置表の絶対の角度に置く (HUD_CFG_VERSION_REF = 'abs'。'b_top' = B の段の上端が基準)。HUD_CENTER の既定を 'eye' に (基準は目の高さ、
    'low' はオプション)。HUD_PLATE_POS の x +0.02 をなくした (二本線とパネルが右へ約 6 cm ずれていた原因の 1 つ)。
    起動時に、窓の大きさと部品の中心をコンソールに 1 行で出す。'auto' にすると 0.1.59 までの置き方。
    その後 (ユーザーと確認): 板 (部品を並べる面、0.536 m の正方形) と覗く窓 (FAR / FAKEFAR の切り取り、0.438 x 0.391 m) を分けた。
    部品の位置は度で書く (HUD_PART_POS_DEG)。角度に一律の倍率 HUD_PART_ANGLE_SCALE (0.7、密度)。覗く窓の大きさ 'hud.window_scale' と
    横幅 'hud.window_width_scale' は、プロファイル・GUI・コンフィグ (POSITION ▸ HUD ▸ WIN SIZE / WIN WIDTH) からその場で変えられる。
    コンフィグの段はクロスヘアの下、頭の 'CONFIG' を外した。
    コンフィグの左パネルで値を持つ項目 (HUD MODE など) は、倒しでは選ぶだけにした (倒しきって戻すと値が 1 つ進んでいた)。
  0.1.61: パネルの大きさと文字の大きさを設定にした (ユーザー 2026-12-03: HUD の配置を直したら、パネルの小ささが目立った)。
    'panel.width_m' (パネルの幅 [m]、PANEL_OVERLAY_WIDTH_M) と 'panel.text_scale' (項目の文字と階層の文字の倍率、PANEL_TEXT_SCALE)。
    プロファイル・GUI・コンフィグ (POSITION ▸ PNL SIZE ▸ PNL WIDTH / TEXT SIZE) からその場で変えられる。
    パネルの絵のテクスチャの大きさ (PANEL_TEX_PX) は変えない (オーバーレイの幅だけ変える)。文字は扇形の幅に入るまで今までどおり縮める。
    選んでいる項目に、中心から項目へ向く矢印を出す (素材 selectdiaglam_arrow.png)。'panel.select_mark' = sector / arrow / both (既定 both)、
    'panel.arrow_scale' で長さ。コンフィグは POSITION ▸ PNL SIZE ▸ SEL MARK / ARROW SIZE。
    パネルの項目の名前を改行できる (3 行まで)。プロファイルの "label" に "GEAR\nDOWN" のように書く (JSON の改行でも、文字の \n でもよい)。
    各行を扇形の幅に、全体を決まった高さに収まるまで文字を縮める。
    中心の円の線 'panel.inner_ring' (既定 入、ユーザーの作例 2026-12-04)。クルーズが入っている間、CRUISE の項目に ping (台形、
    素材 selectdiaglam_ping.png) を出す。標準とセンターで色を分ける (PANEL_PING_COLOR / PANEL_PING_COLOR_CENTER)。
    パネルを横長にできる 'panel.aspect' (既定 1.15、SACC に寄せる。項目の間隔と背景だけを広げ、文字・中心の円は伸ばさない)。
    中心にスティックの位置の点 (◎) 'panel.stick_dot'。描画スレッドが、パネルの絵と点を HUD と同じく出力のテクスチャ (FBO、2 枚を交互) に
    描いて渡す (絵か点の位置が変わったときだけ)。最初は別のオーバーレイを動かしていたが、同じ面で 2 枚が重なって矢印がちらついた
    (ユーザー 2026-12-04)。ping は中心の円の線をまたぐ位置 (PANEL_PING_INSET、SACC と同じ。ユーザー「外に寄りすぎ」)。
    HUD の右の列に、自分で決める通知の段 (CRUISE の下、HUD_IND_SLOTS = 4 段。デバッグ用の段はその下)。プロファイルの
    'hud.indicators' に [{"label": "GEAR", "buttons": [9], "mode": "pulse", "sec": 2.0}, ...] と並べる (ユーザー 2026-12-04:
    GEAR / FLARE / AUTOPILOT などをゲームに合わせて名前と並びを変えたい)。見張った vJoy のボタンが出たら緑の枠の文字を出す。
    'pulse' = 押している間 + sec 秒、'toggle' = 押すたびに出す・消す。パネルの項目の "hud" に名前を書いても光る。
    ゲームの状態 (ギアが下りているか) は読めないので、操作をしたという印。VC コンソールのプロファイルのタブで組める (その場で効く)。
    VC コンソールからの同じ値の命令は、小数 4 桁の差まで同じとみなして捨てる (#159、Muse の指摘)。
    パネルの絵を層に分けた: 背景 → 選んでいる扇形 → 線と文字 の順に alpha_composite で重ねる。0.1.60 までは PIL の ImageDraw が
    下の色を置き換えていたので、選んでいる扇形が背景より薄いとそこだけ透けて見え、文字のふちも背景を消していた (01 の改善の 1)。
    (2026-12-05) デバッグ用の段は通知の列の下ではなく、十字線の上 ('dbg_top') と下 ('dbg_low') に分けて積む (HUD_DEBUG_ROW_PLACE)。
    通知の段の背景は文字の幅だけ ('panel_fit')。起動時の設定 STARTUP_SETTINGS (apply_startup_settings): 起動するプロファイルの
    settings から [CONFIG] の変数を HUD を作る前に上書きする (板の距離 'hud.board_dist_m'、MNVR / BRAKE の表示名、exp.* の実験用など。
    次の起動から効く)。RECENTER は既定で使わない (HUD_RECENTER_ENABLED = False。上下は手で: POSITION ▸ HUD ▸ HUD HEIGHT を右パネルで
    1 mm / 5 mm、VC コンソールの「HUD の上下」)。パネルの項目の hud の印は大文字でもよい。クロスヘアの下にバンク角の目盛り
    (HUD_BANK_*、SACC と同じ弧。指す印は出さない)。この長い説明は docs/joystick_説明.md へ移した (ユーザー 2026-12-05)。
  デバッグログ: print した文字はコンソール (ログとして残す) と HUD の両方に出る (sys.stdout を _HudLogTee に差し替え)。
    HUD では操作インジゲータの上に左揃え、新しい行ほど下。行数は自動 (上端がバージョン表記を越えない)。
    普通 / 大きく の2つの層を同じ場所に取り、HUD_LOG.mode に合う方だけ出す。文字はにじみなし・不透明・濃い薄板 (読みやすさ優先)。
    HUD_LOG_* で設定。hud_log('文字') でも送れる。Hornet に無い文字 ('[' や日本語) は日本語フォントで描く。

■ 構成 (上から順)
  [CONFIG] HUD 設定 / スロットル・リミッター設定 / フォントとボタン記号 (HudFonts)
  HUD (1枚板方式のみ。旧「部品ごとに複数オーバーレイ」方式は削除済み):
    HudAssets       素材 (media/hotas_sacc/ → media/) の読込。透明な余白は切り詰める
    HudLayout       2D レイアウトだけ。部品の大きさと位置 [px] を決める (奥行き・OpenVR を知らない)
    HudDepth        奥行き (視差) の計算だけ。頭の位置から「板に絵をどう写すか」(拡大率, ずらし) を返す
    HudNoticeBoard  システム通知の段 (Bマークなど)。信号 → どの段を何色で出すか (描画を知らない)
    薄板 (HUD_PANEL_*): 線・文字の下はくり抜く (HUD_PANEL_KNOCKOUT, _hud_blit_ko)。線の色に薄板の灰色を混ぜないため。
    HudLog          デバッグログの行をためる (描画を知らない)。HUD_LOG 1つ。_HudLogTee が print をここにも送る。
                    HudPlateOverlay の 'log' 層 (_log_key / _render_log) が操作インジゲータの上に描く
    HudGLContext    OpenGL の環境 (見えない glfw ウィンドウ)。今後オーバーレイを増やしても共有する
    HudPlateOverlay 上を使って描く。素材テクスチャ (PIL で部品を合成、変わった所だけ転送)
                    → FBO で奥行きの写し方を付けて出力テクスチャへ → SteamVR オーバーレイ1枚に渡す。
                    見せ方 (HUD_DEPTH_MODE / set_mode): 'far' = 出力テクスチャを HUD_DEPTH_DISTANCE_M 奥の大きなオーバーレイに渡す。
                    記号の位置は SteamVR が合わせ、こちらは板(窓)からの見える範囲を scissor で切り抜くだけ。
                    'fakefar' (既定) = 同じオーバーレイを板の HUD_FAKEFAR_DIST_M 奥に置き、20m 先に見えるよう写し方を付ける
                    (SteamVR 2.17+ のストリーミングでは重なりが距離で決まり、遠いと他のオーバーレイに隠れるため)。
                    板の位置のオーバーレイには縦線だけ。'plate' は板の上で拡大・ずらしして描く (HudDepth.mapping)。
                    HUD_POSE_SOURCE='hybrid' (既定, fakefar/far): オーバーレイは SteamVR が最新の頭の位置で置き直すが、
                    ゲームの画面は描いたときの頭の位置のまま。なので見える方向はゲームの頭の位置、描く場所は最新の頭の位置から
                    計算し (_far_map の eye_dir)、vsync ごとに描く。ゲームの頭の位置は「画面に出る vsync」まで予約して切り替える。
                    HUD_GAME_SYNC: HUD はすぐ描くが、SteamVR に渡すのはゲームのフレームが画面に出る直前の vsync の後
                    (ゲームの FPS から見積もる)。すぐ渡すと前のゲームの画面と一緒に出ることがあり、揺れになるため。
                    頭の位置 (HUD_POSE_SOURCE='game'): ゲームが描画に使った姿勢 (GetLastPoseForTrackedDeviceIndex) を使い、
                    ゲームのフレームが変わるたびに描き直す。FPS が低くても景色と HUD がずれない。取れなければ予測 (predict)。
                    描くのは専用スレッド (HUD_THREADED)。vsync ごとに1回、その瞬間に見える頭の位置を予測して描く。
                    update_hud_state() は値を預けるだけ。GL の環境はそのスレッドだけが使う。
                    内部の絵は HUD_RENDER_SCALE 倍の細かさ。縮小はミップマップ (glGenerateMipmap) でなめらかにする。
                    出力の解像度は自動でヘッドセットの画素の細かさに合わせる (HUD_TEXTURE_SCALE = None)。
                    立体視 (HUD_STEREO) では左目用・右目用の絵を横に並べ、オーバーレイの
                    SideBySide_Parallel フラグで左右の目に別々に見せる (目の位置 = 頭の姿勢 + getEyeToHeadTransform)。
                    板 (オーバーレイ) の位置は動かさない (動かすと他のオーバーレイに隠れるため)。
                    例外 HUD_LATE_SHIFT ('display' で描き続ける fakefar): ゲームが GPU を使い切ると glFinish が 8～10ms 待たされ、
                    描く回数と頭の位置の新しさが vsync / ゲームに縛られる (上下左右の揺れ)。そこで GPU 待ちはフェンスで見張り、
                    その間も約 1ms ごとに「絵を作った目と最新の予測の目の差 × (1 - t)」だけ遠いオーバーレイを上下左右にずらす
                    (_late_shift_update。GPU を使わない平行移動で、描き直した結果と一致する)。前後 (拡大縮小) は絵のまま。
                    新しい絵を渡しても、SteamVR へのコピー (こちらの GL に積まれ、高負荷では遅れる) の後ろのフェンスが終わるまで
                    ずらしの基準は前の絵のまま (HUD_LATE_SHIFT_WAIT_COPY)。すぐ切り替えると渡すたびに小さく跳ぶ。
  入力: Quaternion / ピボット補正 (PivotCalibrator) / Throttle (リミッター付き) / VirtualDPad / Joystick

■ HUD の信号 (通知の段の 'on' や 'color_rules' に書く名前)
    'vbtn:番号'  vJoy に出したボタン (Joystick が device.set_button を見張って自動で集める)
    'sig:always' 'sig:font_test' 'sig:cruise' 'sig:left_app_menu' 'sig:pov_mode' 'sig:cece27'
    'sig:throttle_over_limit' 'sig:stick_grab' 'sig:throttle_grab' 'sig:mnvr' 'sig:brake' (0.1.42)
  新しい信号は Joystick.update() の self.hud.update_hud_state(signals={...}) に足す。
  通知の段は「段を作る関数」(hud_row_bmark / hud_row_cruise / hud_rows_font_test) で作り、HUD_NOTICE_ROWS の順に並ぶ。
  毎回変わる文字は部品の 'text_fn' (例 hud_text_cruise_power) が values={...} から作る。'reserve' で幅を固定できる。

■ 座標
    シート座標 (TrackingUniverseSeated): x 右+, y 上+, z 手前+ [m]。板の px は 左上原点・右+・下+。
    テクスチャの上下の並びはバックエンドが決める (OpenGL: メモリの1行目 = 絵の下端, HudGfxOpenGL.FLIP_Y)。
    HudPlateOverlay は板の px (左上原点) だけで考え、GPU は HudGfx のメソッドだけで使う (D3D11 を足す準備)。

■ テスト
    実機なしでも、openvr / glfw / OpenGL を偽物に差し替えて HudPlateOverlay を動かせる
    (素材テクスチャの差分更新が、毎回全部描き直した結果と1ピクセルも違わないこと、などを確かめる)。
```
