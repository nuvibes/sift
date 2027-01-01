import { fetchSettingValues, onSettingsSaved, saveSettings } from '$lib/settings-ui/settings';
import { DEFAULT_UNITS, UNITS_KEY, unitSystem, type UnitSystem } from '$lib/shell/measure';
import { CLOCK_KEY, clock } from '$lib/shell/clock.svelte';

export { UNITS_KEY };
export const IMPORTING_TILES_KEY = 'appearance.importing_tiles';

class Appearance {
	units = $state<UnitSystem>(DEFAULT_UNITS);
	importingTiles = $state(false);
	loaded = $state(false);

	#loading: Promise<void> | null = null;

	#discarded = 0;

	load(): Promise<void> {
		if (this.#loading) return this.#loading;
		const asked = this.#discarded;
		this.#loading = (async () => {
			try {
				const values = await fetchSettingValues();
				if (this.#discarded !== asked) return;
				this.units = unitSystem(values.get(UNITS_KEY));
				this.importingTiles = values.get(IMPORTING_TILES_KEY) === true;
				clock.take(values.get(CLOCK_KEY));
			} catch {
			} finally {
				if (this.#discarded === asked) this.loaded = true;
			}
		})();
		return this.#loading;
	}

	forget(): void {
		this.#discarded += 1;
		this.#loading = null;
		this.units = DEFAULT_UNITS;
		this.importingTiles = false;
		clock.reset();
		this.loaded = false;
	}

	follow(saved: Record<string, unknown>): void {
		if (UNITS_KEY in saved) this.units = unitSystem(saved[UNITS_KEY]);
		if (IMPORTING_TILES_KEY in saved) this.importingTiles = saved[IMPORTING_TILES_KEY] === true;
	}

	async setUnits(value: UnitSystem): Promise<void> {
		const previous = this.units;
		this.units = value;
		try {
			await saveSettings({ [UNITS_KEY]: value });
		} catch (error) {
			this.units = previous;
			throw error;
		}
	}
}

export const appearance = new Appearance();

onSettingsSaved((saved) => appearance.follow(saved));
