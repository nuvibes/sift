/* WHY NOT FOLLOWED: routes/downloads/+page.svelte watches `settingChanges` and calls `load` again. */
import type { components } from '$lib/api/schema';
import { fetchSettings } from '$lib/settings-ui/settings';

type SoundEvent = 'done' | 'failed' | 'blocked' | 'empty';

const TONES: Record<SoundEvent, { from: number; to: number; seconds: number }> = {
	done: { from: 660, to: 880, seconds: 0.12 },
	failed: { from: 440, to: 300, seconds: 0.18 },
	blocked: { from: 520, to: 520, seconds: 0.1 },
	empty: { from: 660, to: 990, seconds: 0.22 }
};

const ON = 'download.sound';
const VOLUME = 'download.sound_volume';

export class Sounds {
	on = $state(false);
	volume = $state(0.4);

	#context: AudioContext | null = null;

	async load(): Promise<void> {
		try {
			const sections = await fetchSettings();
			for (const section of sections) {
				for (const entry of section.settings) {
					if (entry.key === ON) this.on = entry.value === true;
					if (entry.key === VOLUME && typeof entry.value === 'number') {
						this.volume = Math.min(1, Math.max(0, entry.value / 100));
					}
				}
			}
		} catch {}
	}

	play(event: SoundEvent): void {
		if (!this.on) return;
		try {
			this.#tone(TONES[event]);
		} catch {}
	}

	#tone({ from, to, seconds }: { from: number; to: number; seconds: number }): void {
		// quirk: Most browsers leave an AudioContext made before any interaction suspended for good
		this.#context ??= new AudioContext();
		const context = this.#context;
		const now = context.currentTime;

		const oscillator = context.createOscillator();
		const gain = context.createGain();
		oscillator.type = 'sine';
		oscillator.frequency.setValueAtTime(from, now);
		oscillator.frequency.linearRampToValueAtTime(to, now + seconds);

		gain.gain.setValueAtTime(0, now);
		gain.gain.linearRampToValueAtTime(this.volume, now + 0.01);
		gain.gain.linearRampToValueAtTime(0, now + seconds);

		oscillator.connect(gain).connect(context.destination);
		oscillator.start(now);
		oscillator.stop(now + seconds + 0.02);
	}
}

export interface Landing {
	kind: SoundEvent;
	count: number;
	assetId: string | null;
	filename: string | null;
}

type Settling = Pick<
	components['schemas']['DownloadItem'],
	'id' | 'status' | 'asset_id' | 'filename'
>;

export class Changes {
	#seen = new Map<string, string>();
	#started = false;

	since(items: Settling[]): Landing[] {
		const landed = new Map<SoundEvent, Settling[]>();
		const active = new Set(['queued', 'running']);
		const kinds: Record<string, SoundEvent> = {
			done: 'done',
			failed: 'failed',
			blocked: 'blocked'
		};

		for (const item of items) {
			const before = this.#seen.get(item.id);
			this.#seen.set(item.id, item.status);
			if (!this.#started || before === undefined || before === item.status) continue;
			const kind = kinds[item.status];
			if (!kind) continue;
			const together = landed.get(kind);
			if (together) together.push(item);
			else landed.set(kind, [item]);
		}

		const busyNow = items.some((item) => active.has(item.status));
		if (this.#started && !busyNow && this.#wasBusy && landed.size > 0) landed.set('empty', []);
		this.#wasBusy = busyNow;
		this.#started = true;

		return [...landed].map(([kind, rows]) => ({
			kind,
			count: rows.length,
			assetId: rows.length === 1 ? (rows[0].asset_id ?? null) : null,
			filename: rows.length === 1 ? (rows[0].filename ?? null) : null
		}));
	}

	#wasBusy = false;
}
