declare const decoder: {
  start(surface: string, width: number, height: number): boolean;
  submit(bytes: ArrayBuffer, offset: number, size: number, idr: boolean, ptsUs: number): number;
  rendered(): number;
  stop(): void;
  shareStart(width: number, height: number): string;
  shareStatus(): string;
  shareAllowInput(): number;
  shareRevokeInput(): number;
  shareStop(): number;
};
export default decoder;
