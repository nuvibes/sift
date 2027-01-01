import type { components } from '$lib/api/schema';
import { API_PREFIX, api, fetchInSession } from '$lib/api/client';
import { Collector, deviceSaid, type BrowserHalf } from './collector';

export type Recording = components['schemas']['Recording'];
export type RecorderState = components['schemas']['RecorderState'];
type Started = components['schemas']['RecordingStarted'];
type Probe = components['schemas']['NetworkProbe-Input'];

const PROBE_TRIES = 3;

export async function probe(now: () => number = () => performance.now()): Promise<Probe> {
	const latency_ms: number[] = [];
	const ask = { cache: 'no-store' as const };
	try {
		for (let n = 0; n < PROBE_TRIES; n += 1) {
			const at = now();
			const answer = await fetchInSession(`${API_PREFIX}/diagnosis/probe`, ask);
			if (!answer.ok) return { latency_ms };
			latency_ms.push(Math.max(0, now() - at));
		}
		const at = now();
		const answer = await fetchInSession(`${API_PREFIX}/diagnosis/probe/download`, ask);
		if (!answer.ok) return { latency_ms };
		const bytes = (await answer.arrayBuffer()).byteLength;
		const seconds = (now() - at) / 1000;
		return {
			latency_ms,
			megabytes_per_second: seconds > 0 ? Math.round((bytes / 1_000_000 / seconds) * 10) / 10 : null
		};
	} catch {
		return { latency_ms };
	}
}

const KEPT = 'sift.recording';

interface Kept {
	id: string;
	ends: number;
	routes: string[];
}

function keep(kept: Kept | null): void {
	try {
		if (kept === null) sessionStorage.removeItem(KEPT);
		else sessionStorage.setItem(KEPT, JSON.stringify(kept));
	} catch {}
}

function kept(): Kept | null {
	try {
		const found = JSON.parse(sessionStorage.getItem(KEPT) ?? 'null') as Kept | null;
		return found && typeof found.id === 'string' && Array.isArray(found.routes) ? found : null;
	} catch {
		return null;
	}
}

class RecorderStore {
	state = $state<RecorderState | null>(null);
	shown = $state<Recording | null>(null);
	busy = $state(false);
	failed = $state(false);
	unread = $state(false);
	failure = $state<unknown>(null);
	mine = $state<string | null>(null);
	private collector: Collector | null = null;
	private asked = 0;
	private ends: ReturnType<typeof setTimeout> | null = null;

	get running(): boolean {
		return Boolean(this.state?.running);
	}

	async load(): Promise<void> {
		try {
			this.state = await api.get<RecorderState>('/diagnosis');
			this.unread = false;
		} catch (error) {
			[this.unread, this.failure] = [true, error];
		}
	}

	async start(collector: Collector = new Collector()): Promise<void> {
		this.busy = true;
		this.failed = false;
		try {
			const started = await api.post<Started>('/diagnosis/start');
			collector.start(started.routes);
			this.collector = collector;
			this.mine = started.id;
			this.asked += 1;
			this.shown = null;
			keep({
				id: started.id,
				ends: Date.now() + started.most_seconds * 1000,
				routes: started.routes
			});
			this.ends = setTimeout(() => void this.stop(), started.most_seconds * 1000);
			await this.load();
		} catch (error) {
			[this.failed, this.failure] = [true, error];
		} finally {
			this.busy = false;
		}
	}

	async resume(collector: Collector = new Collector()): Promise<void> {
		const mine = kept();
		if (mine === null || this.mine !== null) return;
		const left = mine.ends - Date.now();
		if (left <= 0) return keep(null);
		await this.load();
		if (this.state?.running?.id !== mine.id) return keep(null);
		collector.start(mine.routes);
		this.collector = collector;
		this.mine = mine.id;
		this.ends = setTimeout(() => void this.stop(), left);
	}

	async stop(): Promise<void> {
		const id = this.state?.running?.id ?? this.mine;
		if (!id || this.busy) return;
		this.busy = true;
		this.failed = false;
		keep(null);
		if (this.ends !== null) clearTimeout(this.ends);
		this.ends = null;
		let browser: BrowserHalf | null = null;
		if (this.collector && this.mine === id) {
			const kept = this.collector.stop();
			browser = { ...kept, device: deviceSaid(), probe: await probe() };
		}
		this.collector = null;
		this.mine = null;
		try {
			const verdict = await api.post<Recording>(`/diagnosis/${id}/stop`, { body: { browser } });
			this.asked += 1;
			this.shown = verdict;
		} catch (error) {
			[this.failed, this.failure] = [true, error];
		} finally {
			this.busy = false;
			await this.load();
		}
	}

	async open(id: string): Promise<void> {
		const ask = (this.asked += 1);
		try {
			const found = await api.get<Recording>(`/diagnosis/${id}`);
			if (ask === this.asked) this.shown = found;
		} catch {
			if (ask === this.asked) this.unread = true;
		}
	}

	forget(): void {
		this.collector?.stop();
		this.collector = null;
		this.mine = null;
	}
}

export const recorder = new RecorderStore();
