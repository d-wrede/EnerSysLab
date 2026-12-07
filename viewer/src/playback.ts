// Logarithmic simulation-time rates; useful reference rates mark the slider.
export const playbackRates = [
  15 * 60, 30 * 60, 3600, 3 * 3600, 6 * 3600, 12 * 3600,
  86400, 2 * 86400, 3 * 86400, 4 * 86400, 7 * 86400, 14 * 86400,
] as const;
export function playbackRate(position: number): number {
  const clamped = Math.max(0, Math.min(1, position));
  return playbackRates[0] * (playbackRates.at(-1)! / playbackRates[0]) ** clamped;
}
export function sliderPosition(rate: number): number {
  return Math.log(rate / playbackRates[0]) / Math.log(playbackRates.at(-1)! / playbackRates[0]);
}
export function rateLabel(rate: number): string {
  const [unit, divisor] = rate >= 86400 ? ['Tage', 86400] : rate >= 3600 ? ['Stunden', 3600] : ['Minuten', 60];
  const quantity = rate / divisor;
  const text = quantity.toLocaleString('de-DE', {maximumFractionDigits: 1});
  const noun = Math.abs(quantity - 1) < 1e-8 ? ({Tage:'Tag',Stunden:'Stunde',Minuten:'Minute'}[unit]) : unit;
  return `${text} ${noun} / Sekunde`;
}
