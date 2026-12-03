import { pasteboard } from '@kit.BasicServicesKit';
import { util } from '@kit.ArkTS';
import { hilog } from '@kit.PerformanceAnalysisKit';
import native from 'libnn_decoder.so';

interface ShareResult {
  code: number;
  token: string;
  lan: string[];
}

interface ShareStatus {
  phase: number;
  error: number;
  frameError: number;
  hasFrame: boolean;
  controller: boolean;
  input: number;
  frameStage: number;
}

interface HostPairing {
  name: string;
  token: string;
  lan: string[];
  relay: string;
}

const ACCENT = '#2458D3';
const INK = '#172338';
const MUTED = '#526277';
const LINE = '#D9E1ED';

@Component
export struct ShareScreen {
  @State private phase: number = 0;
  @State private hasFrame: boolean = false;
  @State private controller: boolean = false;
  @State private input: number = 0;
  @State private vncPassword: string = '';
  @State private notice: string = '';
  @State private addressOptions: string[] = [];
  @State private testText: string = '';
  @State private testClicks: number = 0;
  private pairCode: string = '';
  private token: string = '';
  private timer: number = -1;
  private frameError: number = 0;
  private frameStage: number = 0;

  aboutToDisappear(): void { this.stop(); }

  private start(): void {
    this.notice = '';
    try {
      const result = JSON.parse(native.shareStart(this.vncPassword)) as ShareResult;
      this.vncPassword = '';
      if (result.code !== 0) {
        this.notice = result.code === -2 ? '没有可用的局域网地址，请先连接 Wi-Fi 或网线。' :
          result.code === -4 ? '端口 48080 已被占用，请关闭占用它的共享服务。' :
          `无法开始共享（${result.code}）。`;
        return;
      }
      this.token = result.token;
      this.addressOptions = result.lan;
      const pairing: HostPairing = { name: '开鸿', token: result.token, lan: result.lan, relay: '' };
      const encoded = new util.Base64Helper().encodeToStringSync(new util.TextEncoder().encodeInto(JSON.stringify(pairing)));
      this.pairCode = `nn1:${encoded.replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '')}`;
      this.phase = 1;
      this.timer = setInterval(() => this.update(), 250);
    } catch (_) {
      this.stop('无法启动屏幕共享。');
    }
  }

  private update(): void {
    const status = JSON.parse(native.shareStatus()) as ShareStatus;
    if (status.phase === 0 || status.phase === 3) {
      this.stop(status.error === -20 ? '本机 VNC 连接失败；请确认服务已开启，并检查密码。' :
        status.error === -22 ? 'VNC 画面尺寸已变化或不受支持，请重新共享。' :
        status.error === -23 ? '连上 VNC 但未收到首帧，请检查本机 VNC 画面。' :
          `VNC 共享已结束（${status.error}）。`);
      return;
    }
    if (!this.hasFrame && status.hasFrame) {
      hilog.info(0x4E4E, 'NNRemoteShare', 'VNC capture produced a JPEG frame');
      this.notice = '';
    }
    if (this.input !== status.input) {
      hilog.info(0x4E4E, 'NNRemoteShare', 'Input authorization changed: %{public}d', status.input);
      if (status.input === 2) this.notice = '键鼠已授权。可以在下方测试点击和输入。';
    }
    this.phase = status.phase;
    this.hasFrame = status.hasFrame;
    this.controller = status.controller;
    this.input = status.input;
    if (status.frameError !== 0 && !status.hasFrame &&
      (status.frameError !== this.frameError || status.frameStage !== this.frameStage)) {
      this.frameError = status.frameError;
      this.frameStage = status.frameStage;
      this.notice = status.frameStage === 1 ? `VNC 像素转换失败（${status.frameError}）。` :
        `VNC 画面 JPEG 编码失败（${status.frameError}）。`;
    }
  }

  private stop(message: string = ''): void {
    if (this.timer !== -1) clearInterval(this.timer);
    this.timer = -1;
    native.shareStop();
    this.phase = 0;
    this.hasFrame = false;
    this.controller = false;
    this.input = 0;
    this.token = '';
    this.pairCode = '';
    this.addressOptions = [];
    this.frameError = 0;
    this.frameStage = 0;
    this.vncPassword = '';
    this.notice = message;
  }

  private allowInput(): void {
    const code = native.shareAllowInput();
    if (code !== 0) this.notice = '请先在控制端打开画面。';
    this.update();
  }

  private copy(text: string, success: string): void {
    pasteboard.getSystemPasteboard().setData(pasteboard.createData(pasteboard.MIMETYPE_TEXT_PLAIN, text))
      .then(() => { this.notice = success; })
      .catch(() => { this.notice = '复制失败，请重试。'; });
  }

  build() {
    Scroll() {
      Column({ space: 16 }) {
        Text('共享这台开鸿').fontSize(25).fontWeight(FontWeight.Bold).fontColor(INK)
        Text('通过本机 VNC 把画面共享给 Windows 浏览器或安卓 NN Remote。请先开启本机 VNC，并将设备接入同一局域网。')
          .fontSize(14).fontColor(MUTED)
        if (this.phase === 0) {
          TextInput({ placeholder: '本机 VNC 密码（未设置则留空）', text: this.vncPassword })
            .type(InputType.Password).maxLength(8).onChange(value => { this.vncPassword = value; })
        }
        Row({ space: 12 }) {
          if (this.phase === 0) {
            Button('开始共享').backgroundColor(ACCENT).onClick(() => this.start())
          } else {
            Text(this.phase === 1 ? '正在连接本机 VNC' : this.hasFrame ? '正在共享画面' : '等待画面')
              .fontSize(14).fontColor(INK)
            Blank()
            Button('停止共享').type(ButtonType.Normal).backgroundColor('#A22C26').onClick(() => this.stop())
          }
        }.width('100%')
        if (this.hasFrame) {
          Column({ space: 10 }) {
            Text('连接方式').fontSize(16).fontWeight(FontWeight.Bold).fontColor(INK)
            ForEach(this.addressOptions, (ip: string) => {
              Row({ space: 12 }) {
                Text(`${ip}:48080`).fontSize(14).fontColor(INK).layoutWeight(1)
                Button('复制 Windows 链接').fontSize(13).type(ButtonType.Normal)
                  .onClick(() => this.copy(`http://${ip}:48080/#token=${this.token}`, '已复制。把链接发到 Windows 浏览器打开。'))
              }.width('100%')
            }, (ip: string) => ip)
            Button('复制 Android 配对码').type(ButtonType.Normal)
              .onClick(() => this.copy(this.pairCode, '已复制。到 Android 的 NN Remote 粘贴配对码。'))
            Text('链接和配对码只在本次共享期间有效，请只发给要连接的人。').fontSize(12).fontColor(MUTED)
          }.alignItems(HorizontalAlign.Start).width('100%').padding(16).backgroundColor(Color.White)
            .borderRadius(10).border({ width: 1, color: LINE })
          Row({ space: 12 }) {
            Text(this.input === 2 ? '键鼠已授权' :
              this.controller ? '控制端已连接，键鼠未授权' : '请先在另一端进入远程画面')
              .fontSize(13).fontColor(INK).layoutWeight(1)
            if (this.input !== 0) {
              Button('撤销键鼠权限').fontSize(13).type(ButtonType.Normal).onClick(() => {
                native.shareRevokeInput();
                this.notice = '已撤销本次键鼠授权。';
                this.update();
              })
            } else {
              Button('允许键鼠').fontSize(13).type(ButtonType.Normal)
                .enabled(this.controller).onClick(() => this.allowInput())
            }
          }.width('100%')
          Column({ space: 9 }) {
            Text('键鼠测试').fontSize(15).fontWeight(FontWeight.Bold).fontColor(INK)
            Text('远程点击计数按钮，然后点击输入框并输入 123。').fontSize(13).fontColor(MUTED)
            Button(`点击次数：${this.testClicks}`).type(ButtonType.Normal).onClick(() => {
              this.testClicks++;
              hilog.info(0x4E4E, 'NNRemoteShare', 'Test button count: %{public}d', this.testClicks);
            })
            TextInput({ placeholder: '在这里测试输入', text: this.testText })
              .onChange(value => {
                if (value === '123' && value !== this.testText) {
                  hilog.info(0x4E4E, 'NNRemoteShare', 'Test field matched the numeric fixture');
                }
                this.testText = value;
              })
          }.alignItems(HorizontalAlign.Start).width('100%').padding(16).backgroundColor(Color.White)
            .borderRadius(10).border({ width: 1, color: LINE })
        }
        if (this.notice !== '') Text(this.notice).fontSize(13).fontColor(MUTED)
      }.alignItems(HorizontalAlign.Start).width('100%').constraintSize({ maxWidth: 680 }).padding(24)
    }.width('100%').layoutWeight(1).align(Alignment.Top)
  }
}
