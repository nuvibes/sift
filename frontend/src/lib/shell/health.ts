interface LoopHealth {
	worstLagSeconds: number;
	heldCount: number;
}

interface ThreadHealth {
	worstWaitSeconds: number;
	fullCount: number;
	waitingSeconds: number;
}

interface DatabaseHealth {
	worstWaitSeconds: number;
	fullCount: number;
	waitingSeconds: number;
	readers: number;
	pointReadsInline: boolean;
	pointReadMicroseconds: number;
	sweeping: string | null;
}

interface QueueHealth {
	worstSeconds: number;
	latestSeconds: number;
	overCount: number;
}

interface WorkKind {
	stage: string;
	runs: number;
	totalMs: number;
	worstMs: number;
}

interface WideRead {
	read: string;
	widestRows: number;
	runs: number;
	totalRows: number;
}

interface Confinement {
	lost: number;
	byWhy: Record<string, number>;
}

export interface ServerHealth {
	confinement: Confinement | null;
	loop: LoopHealth;
	threads: ThreadHealth | null;
	database: DatabaseHealth | null;
	queue: QueueHealth | null;
	work: WorkKind[];
	widest: WideRead[];
}

function numbers(source: unknown, keys: string[]): number[] | null {
	if (typeof source !== 'object' || source === null) return null;
	const record = source as Record<string, unknown>;
	const found = keys.map((key) => record[key]);
	if (found.some((value) => typeof value !== 'number')) return null;
	return found as number[];
}

export async function serverBootId(): Promise<string | null> {
	try {
		const response = await fetch('/health', { credentials: 'same-origin' });
		if (!response.ok) return null;
		const body = (await response.json()) as { boot?: unknown };
		return typeof body.boot === 'string' && body.boot !== '' ? body.boot : null;
	} catch {
		return null;
	}
}

export async function writingStopped(): Promise<boolean> {
	try {
		const response = await fetch('/health', { credentials: 'same-origin' });
		if (!response.ok) return false;
		const body = (await response.json()) as { writing?: unknown };
		return body.writing === 'stopped';
	} catch {
		return false;
	}
}

export interface SqliteEngine {
	version: string;
	fixed: boolean;
}

export async function sqliteEngine(): Promise<SqliteEngine | null> {
	try {
		const response = await fetch('/health', { credentials: 'same-origin' });
		if (!response.ok) return null;
		const body = (await response.json()) as {
			sqlite?: { version?: unknown; wal_reset_fixed?: unknown };
		} | null;
		const sqlite = body?.sqlite;
		if (typeof sqlite?.version !== 'string' || typeof sqlite.wal_reset_fixed !== 'boolean') {
			return null;
		}
		return { version: sqlite.version, fixed: sqlite.wal_reset_fixed };
	} catch {
		return null;
	}
}

export async function fetchHealth(): Promise<ServerHealth | null> {
	let body: unknown;
	try {
		const response = await fetch('/health', { credentials: 'same-origin' });
		if (!response.ok) return null;
		body = await response.json();
	} catch {
		return null;
	}

	const answer = body as {
		loop?: unknown;
		threads?: unknown;
		database?: unknown;
		loop_queue?: unknown;
		slowest_work?: unknown;
		widest_reads?: unknown;
		confinement?: unknown;
	} | null;
	const loop = numbers(answer?.loop, ['worst_lag_seconds', 'held_count']);
	if (loop === null) return null;

	const threads = numbers(answer?.threads, ['worst_wait_seconds', 'full_count', 'waiting_seconds']);
	const database = numbers(answer?.database, [
		'worst_wait_seconds',
		'full_count',
		'waiting_seconds',
		'readers',
		'point_read_us'
	]);

	const queue = numbers(answer?.loop_queue, ['worst_seconds', 'latest_seconds', 'over_count']);

	return {
		confinement: confinementIn(answer?.confinement),
		loop: { worstLagSeconds: loop[0], heldCount: loop[1] },
		queue:
			queue === null
				? null
				: { worstSeconds: queue[0], latestSeconds: queue[1], overCount: queue[2] },
		work: workIn(answer?.slowest_work),
		widest: widestIn(answer?.widest_reads),
		threads:
			threads === null
				? null
				: { worstWaitSeconds: threads[0], fullCount: threads[1], waitingSeconds: threads[2] },
		database:
			database === null
				? null
				: {
						worstWaitSeconds: database[0],
						fullCount: database[1],
						waitingSeconds: database[2],
						readers: database[3],
						pointReadMicroseconds: database[4],
						pointReadsInline: pointReadsInlineIn(answer?.database),
						sweeping: sweepingIn(answer?.database)
					}
	};
}

function confinementIn(source: unknown): Confinement | null {
	const lost = numbers(source, ['lost']);
	if (lost === null) return null;
	const named = (source as Record<string, unknown>).by_why;
	const byWhy: Record<string, number> = {};
	if (typeof named === 'object' && named !== null) {
		for (const [why, count] of Object.entries(named)) {
			if (why !== '' && typeof count === 'number' && count > 0) byWhy[why] = count;
		}
	}
	return { lost: lost[0], byWhy };
}

function pointReadsInlineIn(source: unknown): boolean {
	if (typeof source !== 'object' || source === null) return false;
	return (source as Record<string, unknown>).point_reads === 'inline';
}

function sweepingIn(source: unknown): string | null {
	if (typeof source !== 'object' || source === null) return null;
	const named = (source as Record<string, unknown>).sweeping;
	return typeof named === 'string' && named !== '' ? named : null;
}

function widestIn(source: unknown): WideRead[] {
	if (!Array.isArray(source)) return [];
	const out: WideRead[] = [];
	for (const row of source) {
		const measured = numbers(row, ['widest_rows', 'runs', 'total_rows']);
		const read = (row as Record<string, unknown> | null)?.read;
		if (measured === null || typeof read !== 'string' || read === '') continue;
		out.push({ read, widestRows: measured[0], runs: measured[1], totalRows: measured[2] });
	}
	return out;
}

function workIn(source: unknown): WorkKind[] {
	if (!Array.isArray(source)) return [];
	const out: WorkKind[] = [];
	for (const row of source) {
		const measured = numbers(row, ['runs', 'total_ms', 'worst_ms']);
		const stage = (row as Record<string, unknown> | null)?.stage;
		if (measured === null || typeof stage !== 'string' || stage === '') continue;
		out.push({ stage, runs: measured[0], totalMs: measured[1], worstMs: measured[2] });
	}
	return out;
}
