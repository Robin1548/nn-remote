import { UIAbility } from '@kit.AbilityKit';
import { window } from '@kit.ArkUI';
import { hilog } from '@kit.PerformanceAnalysisKit';

export default class EntryAbility extends UIAbility {
  onForeground(): void { AppStorage.setOrCreate('nnForeground', true); }

  onBackground(): void { AppStorage.setOrCreate('nnForeground', false); }

  onWindowStageCreate(stage: window.WindowStage): void {
    stage.loadContent('pages/Index').catch(() => {
      hilog.error(0x4E4E, 'NNRemote', 'Unable to load the OpenHarmony client page');
    });
  }
}
