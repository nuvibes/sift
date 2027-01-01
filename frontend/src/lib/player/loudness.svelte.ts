import { onSettingsSaved, saveSettings } from '$lib/settings-ui/settings';

const VOLUME_KEY = 'playback.volume';

const SAVE_MS = 400;

function clamped(level: number): number {
	return Math.min(100, Math.max(0, Math.round(level)));
}

class Loudness {
	level = $state(100);

	#saved = 100;
	#timer: ReturnType<typeof setTimeout> | null = null;
	heard(value: unknown): void {
		const level = Number(value);
		if (!Number.isFinite(level)) return;
		this.level = clamped(level);
		this.#saved = this.level;
	}

	set(level: number): void {
		this.level = clamped(level);
		this.#remember();
	}

	#remember(): void {
		if (this.#timer) clearTimeout(this.#timer);
		this.#timer = setTimeout(() => {
			this.#timer = null;
			this.#write();
		}, SAVE_MS);
	}

	settle(): void {
		if (!this.#timer) return;
		clearTimeout(this.#timer);
		this.#timer = null;
		this.#write();
	}

	#write(): void {
		if (this.level === this.#saved) return;
		const level = this.level;
		this.#saved = level;
		void saveSettings({ [VOLUME_KEY]: level }).catch(() => {});
	}
}

export const loudness = new Loudness();

onSettingsSaved((saved) => {
	if (VOLUME_KEY in saved) loudness.heard(saved[VOLUME_KEY]);
});
