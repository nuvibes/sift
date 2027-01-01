import {
	fetchSettings,
	saveSettings,
	type SettingEntry,
	type SettingSection
} from '$lib/settings-ui/settings';
import { settingChanges, whenChanged } from '$lib/library/changes.svelte';
import { toasts } from '$lib/shell/toasts.svelte';

export class SettingsPanel {
	sections = $state<SettingSection[]>([]);
	loading = $state(true);
	failed = $state(false);
	failure = $state<unknown>(null);

	#values = $state<Record<string, unknown>>({});

	constructor() {
		whenChanged(settingChanges, () => void this.load());
	}

	#drawn = false;

	#stamp = 0;
	#written = new Map<string, number>();

	async load(): Promise<void> {
		const asked = this.#stamp;
		const first = !this.#drawn;
		if (first) {
			this.loading = true;
			this.failed = false;
		}
		try {
			const sections = await fetchSettings();
			if (JSON.stringify(sections) === JSON.stringify(this.sections)) return;
			this.sections = sections;
			const values: Record<string, unknown> = {};
			for (const section of sections) {
				for (const entry of section.settings ?? []) values[entry.key] = entry.value;
			}
			for (const [key, stamp] of this.#written) {
				if (stamp > asked) values[key] = this.#values[key];
				else this.#written.delete(key);
			}
			this.#values = values;
		} catch (error) {
			if (first) [this.failed, this.failure] = [true, error];
		} finally {
			if (!this.failed) this.#drawn = true;
			this.loading = false;
		}
	}

	in(section: string): SettingEntry[] {
		return this.sections.find((one) => one.name === section)?.settings ?? [];
	}

	pick(...keys: string[]): SettingEntry[] {
		const all = new Map(
			this.sections.flatMap((section) => section.settings ?? []).map((one) => [one.key, one])
		);
		return keys.map((key) => all.get(key)).filter((one): one is SettingEntry => one !== undefined);
	}

	entry(key: string): SettingEntry | undefined {
		return this.pick(key)[0];
	}

	value(key: string): unknown {
		return this.#values[key];
	}

	async save(key: string, next: unknown): Promise<void> {
		await this.saveAll({ [key]: next });
	}

	async saveAll(updates: Record<string, unknown>): Promise<void> {
		const keys = Object.keys(updates);
		const previous = Object.fromEntries(keys.map((key) => [key, this.#values[key]]));
		for (const key of keys) this.#written.set(key, Number.POSITIVE_INFINITY);
		this.#values = { ...this.#values, ...updates };
		try {
			await saveSettings(updates);
		} catch (error) {
			this.#values = { ...this.#values, ...previous };
			toasts.show("Sift couldn't save that setting", { tone: 'error', failure: error });
		} finally {
			this.#stamp += 1;
			for (const key of keys) this.#written.set(key, this.#stamp);
		}
	}
}
