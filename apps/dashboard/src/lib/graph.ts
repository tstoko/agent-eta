/**
 * Places a dependency graph in columns: everything a step depends on is to its left. Columns by
 * longest path, order within a column by repeated barycentres, then straightening.
 */

export interface Edge {
  from: string;
  to: string;
}
export interface Size {
  width: number;
  height: number;
  gapX: number;
  gapY: number;
}
export interface Point {
  x: number;
  y: number;
}
export interface Layout {
  width: number;
  height: number;
  /** Top left corner of every node. */
  nodes: Map<string, Point>;
  /** Points an edge passes through, from the right side of one node to the left side of another. */
  edges: { edge: Edge; points: Point[] }[];
}

/** Edges that do not close a circle. Reported dependencies can form one. */
function acyclic(ids: readonly string[], edges: readonly Edge[]): Edge[] {
  const after = new Map<string, Edge[]>(ids.map((id) => [id, []]));
  for (const edge of edges) after.get(edge.from)?.push(edge);
  const state = new Map<string, "open" | "done">();
  const kept: Edge[] = [];
  const visit = (id: string): void => {
    state.set(id, "open");
    for (const edge of after.get(id) ?? []) {
      const seen = state.get(edge.to);
      if (seen === "open") continue;
      kept.push(edge);
      if (seen === undefined) visit(edge.to);
    }
    state.set(id, "done");
  };
  for (const id of ids) if (!state.has(id)) visit(id);
  return kept;
}

interface Cell {
  id: string;
  /** Room it takes in its column: a passing edge needs less than a node. */
  height: number;
  y: number;
  before: Cell[];
  after: Cell[];
}

export function layoutGraph(ids: readonly string[], all: readonly Edge[], size: Size): Layout {
  if (ids.length === 0) return { width: 0, height: 0, nodes: new Map(), edges: [] };
  const known = new Set(ids);
  const valid = all.filter((e) => known.has(e.from) && known.has(e.to) && e.from !== e.to);
  const edges = acyclic(ids, valid);
  const column = new Map<string, number>(ids.map((id) => [id, 0]));
  const waiting = new Map<string, number>(ids.map((id) => [id, 0]));
  for (const e of edges) waiting.set(e.to, (waiting.get(e.to) ?? 0) + 1);
  const ready = ids.filter((id) => waiting.get(id) === 0);
  for (let id = ready.shift(); id !== undefined; id = ready.shift()) {
    for (const e of edges) {
      if (e.from !== id) continue;
      column.set(e.to, Math.max(column.get(e.to) ?? 0, (column.get(id) ?? 0) + 1));
      const left = (waiting.get(e.to) ?? 1) - 1;
      waiting.set(e.to, left);
      if (left === 0) ready.push(e.to);
    }
  }

  const columns: Cell[][] = Array.from({ length: Math.max(0, ...column.values()) + 1 }, () => []);
  const cell = (id: string, at: number, height: number): Cell => {
    const made: Cell = { id, height, y: 0, before: [], after: [] };
    columns[at]?.push(made);
    return made;
  };
  const cells = new Map(ids.map((id) => [id, cell(id, column.get(id) ?? 0, size.height)]));
  const passing = size.gapY;
  const routes = edges.map((edge) => {
    const from = column.get(edge.from) ?? 0;
    const to = column.get(edge.to) ?? 0;
    const path = [cells.get(edge.from)];
    for (let at = from + 1; at < to; at += 1)
      path.push(cell(`${edge.from}>${edge.to}`, at, passing));
    path.push(cells.get(edge.to));
    const route = path.filter((c) => c !== undefined);
    route.slice(1).forEach((c, i) => {
      const previous = route[i];
      if (!previous) return;
      previous.after.push(c);
      c.before.push(previous);
    });
    return { edge, route };
  });

  const place = (cellsOfColumn: Cell[]): void => {
    let y = 0;
    for (const c of cellsOfColumn) {
      c.y = y + c.height / 2;
      y += c.height + size.gapY;
    }
  };
  columns.forEach(place);
  const mean = (of: Cell[], otherwise: number): number =>
    of.length === 0 ? otherwise : of.reduce((sum, c) => sum + c.y, 0) / of.length;
  for (let round = 0; round < 12; round += 1) {
    const forward = round % 2 === 0;
    for (const members of forward ? columns : columns.toReversed()) {
      const target = new Map(members.map((c) => [c, mean(forward ? c.before : c.after, c.y)]));
      members.sort((a, b) => (target.get(a) ?? 0) - (target.get(b) ?? 0));
      place(members);
    }
  }
  // Straighten: move towards the neighbours without changing the order or overlapping.
  for (let round = 0; round < 24; round += 1) {
    const forward = round % 2 === 0;
    for (const members of forward ? columns : columns.toReversed()) {
      const wanted = members.map((c) => mean(forward ? c.before : c.after, c.y));
      settle(members, wanted, size.gapY);
    }
  }

  const every = columns.flat();
  const top = Math.min(...every.map((c) => c.y - c.height / 2));
  const bottom = Math.max(...every.map((c) => c.y + c.height / 2));
  const left = (at: number): number => at * (size.width + size.gapX);
  return {
    width: columns.length * (size.width + size.gapX) - size.gapX,
    height: bottom - top,
    nodes: new Map(
      ids.map((id) => [
        id,
        { x: left(column.get(id) ?? 0), y: (cells.get(id)?.y ?? 0) - size.height / 2 - top },
      ]),
    ),
    edges: routes.map(({ edge, route }) => {
      const start = column.get(edge.from) ?? 0;
      const points = route.flatMap((c, i): Point[] => {
        const x = left(start + i);
        const y = c.y - top;
        if (i === 0) return [{ x: x + size.width, y }];
        if (i === route.length - 1) return [{ x, y }];
        return [
          { x, y },
          { x: x + size.width, y },
        ];
      });
      return { edge, points };
    }),
  };
}

/** Positions closest to the wanted ones that keep order and distance: merges what would collide. */
function settle(members: Cell[], wanted: number[], gap: number): void {
  interface Block {
    first: number;
    count: number;
    /** Sum of the positions its first member would like to have. */
    sum: number;
    height: number;
  }
  const blocks: Block[] = [];
  members.forEach((c, i) => {
    let block: Block = {
      first: i,
      count: 1,
      sum: (wanted[i] ?? 0) - c.height / 2,
      height: c.height + gap,
    };
    for (;;) {
      const before = blocks.at(-1);
      if (!before || before.sum / before.count + before.height <= block.sum / block.count) break;
      blocks.pop();
      block = {
        first: before.first,
        count: before.count + block.count,
        sum: before.sum + block.sum - before.height * block.count,
        height: before.height + block.height,
      };
    }
    blocks.push(block);
  });
  for (const block of blocks) {
    let y = block.sum / block.count;
    for (const c of members.slice(block.first, block.first + block.count)) {
      c.y = y + c.height / 2;
      y += c.height + gap;
    }
  }
}

/** A smooth line through the points of an edge. */
export function pathOf(points: readonly Point[]): string {
  return points
    .map((p, i) => {
      if (i === 0) return `M${p.x} ${p.y}`;
      const from = points[i - 1] ?? p;
      if (from.y === p.y) return `L${p.x} ${p.y}`;
      const middle = (from.x + p.x) / 2;
      return `C${middle} ${from.y} ${middle} ${p.y} ${p.x} ${p.y}`;
    })
    .join("");
}
