import { image } from '@kit.ImageKit';
import { ShareScreen } from './ShareScreen';
import { cursorStyle, windowsKey } from '../core/Input';
import { PairStore, decodePairing } from '../core/PairStore';
import { KEY, Pairing, Rect, VideoFrame, fitVideo, parsePairing } from '../core/Protocol';
import { Session, SessionState, idleState } from '../core/Session';
import { mapPoint } from '../core/Routes';

const INK = '#172338';
const MUTED = '#526277';
const LINE = '#D9E1ED';
const BASE = '#F4F7FB';
const ACCENT = '#2458D3';
const LIVE = '#146C45';
const ERROR = '#9D2925';
const VIEWPORT_ID = 'nn-viewport';

@Entry
@Component
struct Index {
  @StorageProp('nnForeground') @Watch('foregroundChanged') foreground: boolean = true;
  @State private shareMode: boolean = false;
  @State private state: SessionState = idleState();
  @State private pair: Pairing | undefined = undefined;
  @State private code: string = '';
  @State private editing: boolean = false;
  @State private remember: boolean = true;
  @State private working: boolean = true;
  @State private message: string = '';
  @State private relayEditing: boolean = false;
  @State private relay: string = '';
  @State private textMode: boolean = false;
  @State private textValue: string = '';
  @State private viewWidth: number = 0;
  @State private viewHeight: number = 0;
  private store: PairStore = new PairStore();
  private canvas: CanvasRenderingContext2D = new CanvasRenderingContext2D(new RenderingContextSettings(true));
  private surface: XComponentController = new XComponentController();
  private canvasReady: boolean = false;
  private pointerInVideo: boolean = false;
  private touchActive: boolean = false;
  private appeared: boolean = false;
  private session: Session = new Session(state => this.onSessionState(state), {
    jpeg: (map, frame, size) => this.drawJpeg(map, frame, size),
    clear: () => this.clearCanvas()
  });

  aboutToAppear(): void {
    this.appeared = true;
    this.store.load().then(pair => {
      if (this.appeared) this.pair = pair;
    }).catch(() => {
      if (this.appeared) this.message = '无法读取已保存的配对。你可以粘贴配对码重新连接。';
    }).finally(() => {
      if (this.appeared) this.working = false;
    });
  }

  aboutToDisappear(): void {
    this.appeared = false;
    this.disconnect();
  }

  onPageHide(): void { this.disconnect(); }

  private foregroundChanged(): void {
    if (!this.foreground) this.disconnect();
  }

  private disconnect(): void {
    this.textMode = false;
    this.textValue = '';
    this.session.disconnect();
  }

  private onSessionState(state: SessionState): void {
    this.state = state;
    if (state.phase !== 'live') {
      this.touchActive = false;
      this.pointerInVideo = false;
      cursorControl.restoreDefault();
    } else if (this.pointerInVideo) {
      cursorControl.setCursor(cursorStyle(state.cursor));
    }
    if (state.phase === 'idle' || state.phase === 'failed') {
      this.textMode = false;
      this.textValue = '';
      this.canvasReady = false;
    }
  }

  private async connect(): Promise<void> {
    if (this.working || !this.foreground) return;
    this.message = '';
    const newPair = this.editing || !this.pair;
    let pair = this.pair;
    if (newPair) {
      try {
        pair = decodePairing(this.code);
      } catch (e) {
        this.message = (e as Error).message;
        return;
      }
    }
    if (!pair) return;
    this.working = true;
    if (newPair && this.remember) {
      try {
        await this.store.save(pair);
        if (this.appeared) this.pair = pair;
      } catch (_) {
        this.message = '配对未保存，本次仍可连接。';
      }
    }
    if (!this.appeared) return;
    this.code = '';
    this.editing = false;
    this.working = false;
    if (this.foreground) this.session.connect(pair);
  }

  private async saveRelay(): Promise<void> {
    if (this.working || !this.pair) return;
    const old = this.pair;
    this.working = true;
    this.message = '';
    try {
      const next = parsePairing(JSON.stringify({ v: old.v, name: old.name, token: old.token, lan: old.lan,
        port: old.port, relay: this.relay.trim() }));
      await this.store.save(next);
      if (this.appeared) {
        this.pair = next;
        this.relayEditing = false;
      }
    } catch (_) {
      this.message = '无法保存中继。请输入 HTTPS 地址，例如 https://relay.example.com:34433。';
    } finally {
      this.working = false;
    }
  }

  private async forget(): Promise<void> {
    if (this.working) return;
    this.working = true;
    this.message = '';
    try {
      await this.store.forget();
      if (this.appeared) {
        this.pair = undefined;
        this.code = '';
        this.editing = false;
        this.relayEditing = false;
        this.session.disconnect();
      }
    } catch (_) {
      this.message = '无法移除已保存的配对，请重试。';
    } finally {
      this.working = false;
    }
  }

  private viewport(): Rect {
    return fitVideo(this.viewWidth, this.viewHeight, this.state.width, this.state.height);
  }

  private clearCanvas(): void {
    if (this.canvasReady) this.canvas.clearRect(0, 0, this.viewWidth, this.viewHeight);
  }

  private drawJpeg(map: image.PixelMap, frame: VideoFrame, size: image.Size): boolean {
    const rect = fitVideo(this.viewWidth, this.viewHeight, frame.width, frame.height);
    if (!this.canvasReady || rect.width === 0 || rect.height === 0) return false;
    const scale = rect.width / frame.width;
    if (frame.flags === KEY) this.clearCanvas();
    this.canvas.drawImage(map, rect.x + frame.x * scale, rect.y + frame.y * scale,
      size.width * scale, size.height * scale);
    return true;
  }

  private mouse(event: MouseEvent): void {
    if (this.state.phase !== 'live') return;
    const inside = mapPoint(this.viewport(), event.x, event.y, false) !== undefined;
    if (inside !== this.pointerInVideo) {
      this.pointerInVideo = inside;
      if (inside) cursorControl.setCursor(cursorStyle(this.state.cursor));
      else cursorControl.restoreDefault();
    }
    if (event.action === MouseAction.Move) {
      this.session.mouse(event.x, event.y, 'move_abs', 'left');
      return;
    }
    const button = event.button === MouseButton.Left ? 'left' : event.button === MouseButton.Right ? 'right' :
      event.button === MouseButton.Middle ? 'middle' : '';
    if (!button) return;
    if (event.action === MouseAction.Press && inside) {
      focusControl.requestFocus(VIEWPORT_ID);
      this.session.mouse(event.x, event.y, 'down_abs', button);
    } else if (event.action === MouseAction.Release) {
      this.session.mouse(event.x, event.y, 'up_abs', button);
    }
  }

  private touch(event: TouchEvent): void {
    if (this.state.phase !== 'live' || event.source !== SourceType.TouchScreen) return;
    if (event.type === TouchType.Cancel || event.touches.length > 1) {
      this.session.releaseInput();
      this.touchActive = false;
      return;
    }
    const touch = event.changedTouches[0];
    if (!touch) return;
    if (event.type === TouchType.Down) {
      focusControl.requestFocus(VIEWPORT_ID);
      this.touchActive = this.session.mouse(touch.x, touch.y, 'down_abs', 'left');
    } else if (this.touchActive && event.type === TouchType.Move) {
      this.session.mouse(touch.x, touch.y, 'move_abs', 'left');
    } else if (this.touchActive && event.type === TouchType.Up) {
      this.session.mouse(touch.x, touch.y, 'up_abs', 'left');
      this.touchActive = false;
    }
  }

  @Builder
  header() {
    Row({ space: 12 }) {
      Image($r('app.media.nn_icon')).width(32).height(32).borderRadius(7).accessibilityLevel('no')
      Text('NN Remote').fontSize(18).fontWeight(FontWeight.Bold).fontColor(INK)
      Blank()
      Text(this.state.phase === 'live' ? '已连接' : this.state.phase === 'opening' ? '正在连接' :
        this.state.phase === 'failed' ? '连接失败' : '未连接')
        .fontSize(13).fontWeight(FontWeight.Medium)
        .fontColor(this.state.phase === 'live' ? LIVE : this.state.phase === 'failed' ? ERROR : MUTED)
    }
    .width('100%').height(56).padding({ left: 20, right: 20 }).backgroundColor(Color.White)
    .border({ width: { bottom: 1 }, color: LINE })
  }

  @Builder
  pairing() {
    Scroll() {
      Column({ space: 16 }) {
        Column({ space: 7 }) {
          Text('连接到 Windows').fontSize(27).fontWeight(FontWeight.Bold).fontColor(INK)
          Text('从 Windows 主机复制配对码。连接时会先尝试 P2P。').fontSize(14).fontColor(MUTED)
        }.width('100%').alignItems(HorizontalAlign.Start)

        if (this.pair && !this.editing) {
          Column({ space: 9 }) {
            Text('已保存的主机').fontSize(13).fontColor(MUTED)
            Text(this.pair.name || 'Windows 主机').fontSize(18).fontWeight(FontWeight.Medium).fontColor(INK)
            Text(this.pair.relay || '未配置中继 · 局域网连接').fontSize(13).fontColor(MUTED)
              .maxLines(2).textOverflow({ overflow: TextOverflow.Ellipsis })
            if (this.relayEditing) {
              Text('自建中继地址').fontSize(14).fontWeight(FontWeight.Medium).fontColor(INK)
              TextInput({ placeholder: 'https://relay.example.com:34433', text: this.relay })
                .accessibilityText('自建中继地址').maxLength(270).onChange(value => { this.relay = value; })
              Row({ space: 8 }) {
                Button('保存').enabled(!this.working).onClick(() => this.saveRelay())
                Button('取消', { type: ButtonType.Normal }).buttonStyle(ButtonStyleMode.TEXTUAL)
                  .enabled(!this.working).onClick(() => { this.relayEditing = false; })
              }
            } else {
              Flex({ wrap: FlexWrap.Wrap }) {
                Button('编辑中继', { type: ButtonType.Normal }).buttonStyle(ButtonStyleMode.TEXTUAL)
                  .enabled(!this.working).onClick(() => { this.relay = this.pair?.relay ?? ''; this.relayEditing = true; })
                Button('更换主机', { type: ButtonType.Normal }).buttonStyle(ButtonStyleMode.TEXTUAL)
                  .enabled(!this.working).onClick(() => { this.editing = true; this.code = ''; })
                Button('忘记配对', { type: ButtonType.Normal }).buttonStyle(ButtonStyleMode.TEXTUAL)
                  .enabled(!this.working).onClick(() => this.forget())
              }.width('100%')
            }
          }.width('100%').alignItems(HorizontalAlign.Start).padding(14).backgroundColor(BASE).borderRadius(8)
        } else {
          Column({ space: 7 }) {
            Text('配对码').fontSize(14).fontWeight(FontWeight.Medium).fontColor(INK)
            TextInput({ placeholder: 'nn1:…', text: this.code })
              .type(InputType.Password).accessibilityText('配对码').showPasswordIcon(false)
              .maxLength(4100).height(45).onChange(value => { this.code = value; })
              .onSubmit(() => this.connect()).enterKeyType(EnterKeyType.Go)
            Row({ space: 8 }) {
              Toggle({ type: ToggleType.Checkbox, isOn: this.remember }).accessibilityText('保存配对到此设备')
                .onChange(value => { this.remember = value; })
              Text('保存配对到此设备').fontSize(13).fontColor(MUTED)
            }.margin({ top: 3 })
            if (this.pair) {
              Button('返回已保存主机', { type: ButtonType.Normal }).buttonStyle(ButtonStyleMode.TEXTUAL)
                .onClick(() => { this.editing = false; this.code = ''; })
            }
          }.width('100%').alignItems(HorizontalAlign.Start)
        }

        if (this.message || this.state.phase === 'failed') {
          Text(this.message || this.state.detail).fontSize(14).fontColor(ERROR).width('100%')
        }
        Button(this.state.phase === 'failed' && this.pair && !this.editing ? '重新连接' : '连接',
          { type: ButtonType.Normal })
          .backgroundColor(ACCENT).fontColor(Color.White).height(44).borderRadius(8).width('100%')
          .enabled(!this.working && !this.relayEditing && ((this.pair !== undefined && !this.editing) || this.code.trim().length > 0))
          .onClick(() => this.connect())
      }.width('100%').constraintSize({ maxWidth: 580 }).alignItems(HorizontalAlign.Start)
      .padding(24).borderRadius(12).backgroundColor(Color.White).border({ width: 1, color: LINE })
    }.width('100%').layoutWeight(1).align(Alignment.Top).padding({ top: 36, bottom: 24, left: 16, right: 16 })
  }

  @Builder
  video() {
    Stack({ alignContent: Alignment.TopStart }) {
      if (this.state.avc) {
        XComponent({ id: 'nn-avc', type: XComponentType.SURFACE, controller: this.surface })
          .width(Math.max(1, this.viewport().width)).height(Math.max(1, this.viewport().height))
          .position({ x: this.viewport().x, y: this.viewport().y }).hitTestBehavior(HitTestMode.None)
          .onLoad(() => this.session.setSurface(this.surface.getXComponentSurfaceId()))
          .onDestroy(() => this.session.setSurface(''))
      } else {
        Canvas(this.canvas).width('100%').height('100%').hitTestBehavior(HitTestMode.None)
          .onReady(() => { this.canvasReady = true; })
      }
      if (this.state.phase === 'opening') {
        Column({ space: 14 }) {
          LoadingProgress().width(27).height(27).color('#B9CBFF').accessibilityLevel('no')
          Text(this.state.detail).fontColor(Color.White).fontSize(15)
          Text('收到第一帧后即可操作').fontColor('#BCC8D9').fontSize(13)
        }.width('100%').height('100%').justifyContent(FlexAlign.Center).hitTestBehavior(HitTestMode.None)
      }
    }
    .id(VIEWPORT_ID).width('100%').layoutWeight(1).backgroundColor('#101722').clip(true).borderRadius(8)
    .accessibilityText('远程桌面画面').focusable(true)
    .onAreaChange((_old, area) => {
      this.viewWidth = Number(area.width);
      this.viewHeight = Number(area.height);
      this.session.resize(this.viewWidth, this.viewHeight);
    })
    .onHover(isHover => {
      if (!isHover) {
        this.pointerInVideo = false;
        cursorControl.restoreDefault();
      }
    })
    .onMouse(event => this.mouse(event))
    .onTouch(event => this.touch(event))
    .onAxisEvent(event => {
      if (mapPoint(this.viewport(), event.x, event.y, false)) {
        // ArkUI reports scroll distance; translate it to Windows wheel units (120 per detent).
        const dy = Math.round(-event.getVerticalAxisValue() * 3);
        const dx = Math.round(event.getHorizontalAxisValue() * 3);
        this.session.wheel(event.x, event.y, dx, dy);
      }
    })
    .onKeyEvent((event: KeyEvent): boolean => {
      if (!this.textMode && this.session.key(windowsKey(event.keyCode), event.type === KeyType.Down)) {
        event.stopPropagation();
        return true;
      }
      return false;
    })
    .onBlur(() => this.session.releaseInput())
  }

  @Builder
  connected() {
    Column({ space: 10 }) {
      Row({ space: 8 }) {
        Text(this.state.path || 'Windows 主机').fontSize(14).fontColor(INK).fontWeight(FontWeight.Medium)
          .maxLines(1).textOverflow({ overflow: TextOverflow.Ellipsis }).layoutWeight(1)
        Button('发文字', { type: ButtonType.Normal }).buttonStyle(ButtonStyleMode.TEXTUAL)
          .enabled(this.state.phase === 'live').onClick(() => { this.textMode = !this.textMode; })
        Button(this.state.phase === 'opening' ? '取消' : '断开',
          { type: ButtonType.Normal }).buttonStyle(ButtonStyleMode.TEXTUAL)
          .fontColor(ERROR).onClick(() => this.disconnect())
      }.width('100%')
      this.video()
      if (this.textMode) {
        Row({ space: 8 }) {
          TextInput({ placeholder: '在 Windows 当前输入位置输入文字', text: this.textValue })
            .accessibilityText('要发送的文字').maxLength(160).layoutWeight(1).onChange(value => { this.textValue = value; })
          Button('发送').enabled(this.textValue.length > 0).onClick(() => {
            if (this.session.text(this.textValue)) this.textValue = '';
          })
        }.width('100%')
      }
      if (this.state.phase === 'live') {
        Row({ space: 8 }) {
          Text(this.state.avc ? 'H.264' : 'JPEG').fontSize(12).fontWeight(FontWeight.Medium).fontColor(INK)
          Text(`${this.state.width} × ${this.state.height}`).fontSize(12).fontColor(MUTED)
          Blank()
          Text('点击画面后使用键盘').fontSize(12).fontColor(MUTED)
        }.width('100%')
      }
    }.width('100%').layoutWeight(1).padding({ left: 14, right: 14, top: 6, bottom: 12 })
  }

  build() {
    Column() {
      this.header()
      if (this.state.phase === 'idle' || this.state.phase === 'failed') {
        Row({ space: 8 }) {
          Button('连接设备').fontSize(14).type(ButtonType.Normal)
            .backgroundColor(this.shareMode ? Color.White : ACCENT).fontColor(this.shareMode ? INK : Color.White)
            .onClick(() => { this.shareMode = false; })
          Button('共享这台开鸿').fontSize(14).type(ButtonType.Normal)
            .backgroundColor(this.shareMode ? ACCENT : Color.White).fontColor(this.shareMode ? Color.White : INK)
            .onClick(() => { this.shareMode = true; })
        }.width('100%').padding({ left: 20, right: 20, top: 10, bottom: 4 })
      }
      if (this.shareMode) {
        ShareScreen()
      } else if (this.state.phase === 'idle' || this.state.phase === 'failed') {
        this.pairing()
      } else {
        this.connected()
      }
    }.width('100%').height('100%').backgroundColor(BASE)
  }
}
