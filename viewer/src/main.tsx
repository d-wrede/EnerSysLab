import { createRoot } from 'react-dom/client';
import { Player } from './Player';
import type { Replay } from './data';
import styles from './style.css?inline';
const style = document.createElement('style'); style.textContent = styles; document.head.append(style);
const root = createRoot(document.getElementById('root')!);
async function start() {
  try {
    const embedded = document.getElementById('replay-data');
    const packed = embedded?.dataset.encoding === 'gzip-base64';
    const decoded = packed ? await new Response(new Blob([Uint8Array.from(atob(embedded!.textContent!), c => c.charCodeAt(0))]).stream().pipeThrough(new DecompressionStream('gzip'))).text() : embedded?.textContent;
    const data: Replay = embedded ? JSON.parse(decoded!) : await fetch('/replay.json').then(r => { if (!r.ok) throw new Error('Zuerst replay.json nach viewer/public exportieren (siehe docs/replay.md).'); return r.json(); });
    if (data.replay_version !== '1.0') throw new Error('Unbekannte Replay-Version');
    root.render(<Player data={data}/>);
  } catch (error) { root.render(<main><h1>Jahresfilm kann nicht geladen werden</h1><p>{String(error)}</p></main>); }
}
void start();
