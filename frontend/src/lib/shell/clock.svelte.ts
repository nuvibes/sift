import { onSettingsSaved } from '$lib/settings-ui/settings';
import { session } from '$lib/shell/session.svelte';

export const CLOCK_KEY = 'appearance.clock';

export type Clock = '12' | '24';

const DEFAULT_CLOCK: Clock = '12';

function clockOf(value: unknown): Clock {
	return value === '24' ? '24' : DEFAULT_CLOCK;
}

function zoneOf(value: unknown): string | undefined {
	return typeof value === 'string' && value !== '' ? value : undefined;
}

class ClockPreference {
	hours = $state<Clock>(DEFAULT_CLOCK);
	#named = $state<{ zone: string | undefined } | null>(null);

	get zone(): string | undefined {
		return this.#named === null ? zoneOf(session.viewer?.zone) : this.#named.zone;
	}

	takeZone(value: unknown): void {
		this.#named = value === undefined ? null : { zone: zoneOf(value) };
	}

	take(value: unknown): void {
		this.hours = clockOf(value);
	}

	reset(): void {
		this.hours = DEFAULT_CLOCK;
	}

	follow(saved: Record<string, unknown>): void {
		if (CLOCK_KEY in saved) this.take(saved[CLOCK_KEY]);
	}
}

export const clock = new ClockPreference();

onSettingsSaved((saved) => clock.follow(saved));
