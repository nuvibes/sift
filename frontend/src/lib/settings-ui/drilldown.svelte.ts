import type { Snippet } from 'svelte';

class Drilldown {
	title = $state<string | null>(null);
	body = $state<Snippet | null>(null);
	door = $state<string | null>(null);

	#owners = new Map<string, () => void>();
	#sections = new Map<string, () => void>();

	open(title: string, body: Snippet, door?: string): void {
		this.title = title;
		this.body = body;
		this.door = door ?? null;
	}

	close(): void {
		this.title = null;
		this.body = null;
		this.door = null;
	}

	own(keys: readonly string[], open: () => void): () => void {
		for (const key of keys) this.#owners.set(key, open);
		return () => {
			for (const key of keys) {
				if (this.#owners.get(key) === open) this.#owners.delete(key);
			}
		};
	}

	ownSection(section: string, open: () => void): () => void {
		this.#sections.set(section, open);
		return () => {
			if (this.#sections.get(section) === open) this.#sections.delete(section);
		};
	}

	reveal(key: string, section?: string): boolean {
		const open =
			this.#owners.get(key) ?? (section === undefined ? undefined : this.#sections.get(section));
		if (!open) return false;
		open();
		return true;
	}
}

export const drilldown = new Drilldown();

export function filedUnder(
	declared: readonly { key?: string; name?: string; page?: string }[],
	page: string
): string[] {
	return declared.flatMap((entry) => {
		if (entry.page !== page) return [];
		if (entry.key) return [entry.key];
		return entry.name ? [byName(entry.name)] : [];
	});
}

export function byName(name: string): string {
	return `name:${name.trim().toLowerCase()}`;
}
