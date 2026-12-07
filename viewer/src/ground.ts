import { layout } from './tempelhof-layout';

export interface GroundTile {
  chain: number;
  cell: number;
  surface: 'left' | 'right' | 'floor';
  vertices: number[][];
}

/** A schematic of independent soil chains, not a 2D temperature solution. */
export function groundTiles(rows: number, cells: number, bottomChain = rows - 1): GroundTile[] {
  const p = layout.pit;
  const tiles: GroundTile[] = [];
  for (let chain = 0; chain < rows; chain++) {
    const a = chain / rows, b = (chain + 1) / rows;
    const y0 = p.top + a * (p.bottom - p.top), y1 = p.top + b * (p.bottom - p.top);
    for (let cell = 0; cell < cells; cell++) {
      const inner = cell * layout.ground.sideWidth / cells;
      const outer = (cell + 1) * layout.ground.sideWidth / cells;
      const l0 = p.left + a * (p.bottomLeft - p.left), l1 = p.left + b * (p.bottomLeft - p.left);
      const r0 = p.right + a * (p.bottomRight - p.right), r1 = p.right + b * (p.bottomRight - p.right);
      tiles.push({chain, cell, surface: 'left', vertices: [[l0-inner,y0],[l0-outer,y0],[l1-outer,y1],[l1-inner,y1]]});
      tiles.push({chain, cell, surface: 'right', vertices: [[r0+inner,y0],[r1+inner,y1],[r1+outer,y1],[r0+outer,y0]]});
      if (chain === bottomChain) {
        const top = p.bottom + cell * layout.ground.floorDepth / cells;
        const bottom = p.bottom + (cell + 1) * layout.ground.floorDepth / cells;
        tiles.push({chain, cell, surface: 'floor', vertices: [[p.bottomLeft,top],[p.bottomRight,top],[p.bottomRight,bottom],[p.bottomLeft,bottom]]});
      }
    }
  }
  return tiles;
}
