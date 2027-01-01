import type { components } from '$lib/api/schema';
import { newSittingId } from '$lib/player/sitting.svelte';
import { FilledClock, SeekLog, SpeedTimes } from '$lib/player/inside';

const MAX_WATCH_MS = 24 * 60 * 60 * 1000;

export const LEAVING_WAIT_MS = 1000;

export type WatchPiece = Pick<
	components['schemas']['ViewReport'],
	| 'watch_ms'
	| 'already_reported_ms'
	| 'position_ms'
	| 'ended'
	| 'heat'
	| 'sitting'
	| 'seeks'
	| 'start_ms'
	| 'seek_log'
	| 'speeds'
	| 'fullscreen_ms'
	| 'completions'
>;

export interface Watched {
	position(): number;
	duration(): number;
	rate(): number;
	playhead(): number | null;
	viewAt(): number;
	post(piece: WatchPiece, final: boolean, after?: Promise<void>): Promise<unknown>;
}

export class WatchReport {
	sitting = newSittingId();
	private seeks = 0;
	private startMs: number | null = null;
	private seekLog = new SeekLog();
	private speedTimes = new SpeedTimes();
	private filled = new FilledClock();
	private passes = { count: 0 };
	private watchedMs = 0;
	private lastTick = 0;
	private reported = false;
	private sentMs: number | null = null;
	private announced = false;
	private reachedTheEnd = false;
	private heat: Record<number, number> = {};
	private tickAt: number | null = null;
	private watched: Watched;
	private buckets: number;

	constructor(watched: Watched, buckets: number) {
		this.watched = watched;
		this.buckets = buckets;
	}

	start(): void {
		this.filled.start();
	}

	stop(): void {
		this.filled.stop();
	}

	restart(): void {
		this.sitting = newSittingId();
		this.seeks = 0;
		this.startMs = null;
		this.seekLog = new SeekLog();
		this.speedTimes = new SpeedTimes();
		this.filled.stop();
		this.filled = new FilledClock();
		this.filled.start();
		this.passes = { count: 0 };
		this.reported = false;
		this.sentMs = null;
		this.announced = false;
		this.watchedMs = 0;
		this.lastTick = 0;
		this.tickAt = null;
		this.heat = {};
		this.reachedTheEnd = false;
	}

	begin(): void {
		this.lastTick = performance.now();
		this.tickAt = this.watched.position();
		const at = this.watched.playhead();
		if (this.startMs === null && at !== null) this.startMs = Math.round(at * 1000);
	}

	accumulate(): void {
		if (!this.lastTick) return;
		const spent = performance.now() - this.lastTick;
		this.watchedMs += spent;
		this.speedTimes.add(this.watched.rate(), spent);
		this.spreadHeat(spent, this.tickAt, this.watched.position());
		this.lastTick = 0;
		this.tickAt = null;
	}

	tick(): void {
		this.accumulate();
		this.begin();
		this.countIfEarned();
	}

	ended(): void {
		this.reachedTheEnd = true;
		this.passes.count += 1;
	}

	private letGo: (() => void) | null = null;

	async report(held = false): Promise<void> {
		if (this.reported) return;
		this.reported = true;
		this.accumulate();
		await this.send(true, held ? this.hold() : undefined);
	}

	release(): void {
		this.letGo?.();
	}

	private hold(): Promise<void> {
		this.release();
		return new Promise((resolve) => {
			const go = () => {
				clearTimeout(timer);
				if (this.letGo === go) this.letGo = null;
				resolve();
			};
			const timer = setTimeout(go, LEAVING_WAIT_MS);
			this.letGo = go;
		});
	}

	async closePass(): Promise<void> {
		const sitting = this.sitting;
		const recorded = await this.send(false);
		if (recorded === null || this.sitting !== sitting) return;
		const sent = this.sentMs ?? 0;
		this.watchedMs = Math.max(0, this.watchedMs - Math.min(recorded, sent));
		this.sentMs = sent > recorded ? sent - recorded : null;
		this.announced = false;
	}

	private countIfEarned(): void {
		const at = this.watched.viewAt();
		if (this.announced || this.reported || at <= 0 || this.watchedMs < at) return;
		this.announced = true;
		void this.send(false);
	}

	private async send(final: boolean, after?: Promise<void>): Promise<number | null> {
		const total = Math.min(Math.round(this.watchedMs), MAX_WATCH_MS);
		const before = this.sentMs;
		const piece = Math.max(0, total - (before ?? 0));
		const stoppedAt = Math.min(
			Math.max(0, Math.round(this.watched.position() * 1000)),
			MAX_WATCH_MS
		);
		const map = this.heatToSend();
		const jumps = this.seeks;
		const heat = this.heat;
		const log = this.seekLog;
		const moves = log.read();
		const times = this.speedTimes;
		const speeds = times.read();
		const clock = this.filled;
		const fullscreen = clock.read();
		const counted = this.passes;
		const completions = counted.count;
		const sitting = this.sitting;
		this.sentMs = total;
		this.seeks = 0;
		log.spend(moves.length);
		times.spend(speeds);
		clock.spend(fullscreen);
		counted.count = 0;
		for (const [bucket, spent] of Object.entries(map)) {
			const left = (heat[Number(bucket)] ?? 0) - spent;
			if (left > 0) heat[Number(bucket)] = left;
			else delete heat[Number(bucket)];
		}
		try {
			await this.watched.post(
				{
					watch_ms: piece,
					already_reported_ms: before,
					position_ms: stoppedAt,
					ended: this.reachedTheEnd,
					heat: map,
					sitting: this.sitting,
					seeks: jumps,
					start_ms: this.startMs,
					seek_log: moves,
					speeds,
					fullscreen_ms: fullscreen,
					completions
				},
				final,
				after
			);
			return total;
		} catch {
			log.back(moves);
			for (const [rate, ms] of Object.entries(speeds)) times.add(Number(rate), ms);
			clock.carry(fullscreen);
			counted.count += completions;
			for (const [bucket, spent] of Object.entries(map))
				heat[Number(bucket)] = (heat[Number(bucket)] ?? 0) + spent;
			if (this.sitting !== sitting) return null;
			this.seeks += jumps;
			this.unsend(piece);
			return null;
		}
	}

	private unsend(ms: number): void {
		const sent = this.sentMs ?? 0;
		this.watchedMs += Math.max(0, ms - sent);
		this.sentMs = sent > ms ? sent - ms : null;
	}

	private spreadHeat(ms: number, fromSeconds: number | null, toSeconds: number): void {
		const duration = this.watched.duration();
		if (fromSeconds === null || ms <= 0 || !(duration > 0)) return;
		const add = (bucket: number | null, amount: number) => {
			if (bucket !== null && amount > 0) this.heat[bucket] = (this.heat[bucket] ?? 0) + amount;
		};

		const moved = (toSeconds - fromSeconds) * 1000;
		const played = moved > 0 && Math.abs(moved - ms) <= Math.max(500, ms);
		if (Math.abs(moved) > Math.max(500, ms)) {
			this.seeks += 1;
			this.seekLog.note(fromSeconds, toSeconds);
		}
		const first = this.bucketAt(fromSeconds);
		if (!played) {
			add(first, ms);
			return;
		}

		const last = this.bucketAt(toSeconds);
		if (first === null || last === null) return;
		if (first === last) {
			add(first, ms);
			return;
		}

		const slice = duration / this.buckets;
		const span = toSeconds - fromSeconds;
		for (let bucket = first; bucket <= last; bucket += 1) {
			const overlap =
				Math.min(toSeconds, (bucket + 1) * slice) - Math.max(fromSeconds, bucket * slice);
			add(bucket, ms * (overlap / span));
		}
	}

	private heatToSend(): Record<string, number> {
		const out: Record<string, number> = {};
		for (const [bucket, spent] of Object.entries(this.heat)) {
			const whole = Math.min(Math.round(spent), MAX_WATCH_MS);
			if (whole > 0) out[bucket] = whole;
		}
		return out;
	}

	private bucketAt(seconds: number): number | null {
		const duration = this.watched.duration();
		if (!(duration > 0) || !Number.isFinite(seconds) || seconds < 0) return null;
		return Math.min(this.buckets - 1, Math.floor((seconds / duration) * this.buckets));
	}
}
