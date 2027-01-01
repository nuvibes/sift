import { api, ApiError } from '$lib/api/client';
import { mine } from '$lib/library/changes.svelte';
import type { SavedCell } from './cell.svelte';
import type { components } from '$lib/api/schema';

export type Preset = components['schemas']['ArrangementOut'];

export class NameTaken extends Error {}

export type { SavedCell };

type WallBody = Omit<components['schemas']['ArrangementBody'], 'name'>;

const ROOT = '/theater/arrangements';

async function refusing<T>(work: () => Promise<T>): Promise<T> {
	try {
		return await work();
	} catch (failure) {
		if (failure instanceof ApiError && failure.status === 409) {
			throw new NameTaken(failure.detail ?? failure.message);
		}
		throw failure;
	}
}

class Presets {
	items = $state<Preset[]>([]);
	loaded = $state(false);
	busy = $state(false);
	asking = $state<{ over: Preset | null } | null>(null);

	ask(over: Preset | null = null): void {
		this.asking = { over };
	}

	#reading: Promise<void> | null = null;

	async ensure(): Promise<void> {
		if (this.loaded) return;
		await (this.#reading ?? this.reload());
	}

	async reload(): Promise<void> {
		const reading = this.#read();
		this.#reading = reading;
		try {
			await reading;
		} finally {
			if (this.#reading === reading) this.#reading = null;
		}
	}

	async #read(): Promise<void> {
		this.busy = true;
		try {
			const answer = await api.get<components['schemas']['Arrangements']>(ROOT);
			this.items = answer.items;
			this.loaded = true;
		} finally {
			this.busy = false;
		}
	}

	async save(name: string, wall: WallBody): Promise<Preset> {
		const made = await refusing(() => api.post<Preset>(ROOT, { body: { name, ...wall } }));
		await this.reload();
		return made;
	}

	async update(id: string, name: string, wall: WallBody): Promise<Preset> {
		const changed = await refusing(() =>
			api.patch<Preset>(`${ROOT}/${id}`, { body: { name, ...wall } })
		);
		await this.reload();
		return changed;
	}

	async rename(kept: Preset, name: string): Promise<Preset> {
		return this.update(kept.id, name, {
			layout: kept.layout,
			shape: kept.shape as never,
			cells: kept.cells
		});
	}

	async byId(id: string): Promise<Preset | null> {
		await this.ensure();
		return this.items.find((item) => item.id === id) ?? null;
	}

	async remove(id: string): Promise<void> {
		const at = this.items.findIndex((item) => item.id === id);
		const gone = this.items[at];
		this.items = this.items.filter((item) => item.id !== id);
		try {
			await api.del(`${ROOT}/${id}`);
		} catch (failure) {
			if (gone && !this.items.some((item) => item.id === id)) {
				this.items = [...this.items.slice(0, at), gone, ...this.items.slice(at)];
			}
			throw failure;
		}
	}
}

export const presets = new Presets();

mine.subscribe(() => {
	if (presets.loaded) void presets.reload();
});
