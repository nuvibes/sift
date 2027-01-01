import { previewUrl, type Pictured } from '$lib/entity/art';
import { PreviewLoader } from '$lib/grid/viewport.svelte';

export function canPreview(item: { media_type: string; concealed?: boolean }): boolean {
	if (item.concealed) return false;
	return item.media_type === 'video' || item.media_type === 'gif';
}

export class HoverPreviews {
	hovered = $state<string | null>(null);

	#loader = new PreviewLoader();

	enter(item: Pictured, hovering: boolean, previewable: boolean): void {
		const id = item.id;
		if (!hovering) {
			if (this.hovered === id) this.hovered = null;
			return;
		}
		this.hovered = id;
		if (!previewable) return;
		void this.#loader.prefetch(id, previewUrl(item));
	}

	srcFor(id: string): string | undefined {
		return this.#loader.urlFor(id);
	}

	playing(id: string): boolean {
		return this.hovered === id;
	}

	dispose(): void {
		this.hovered = null;
		this.#loader.dispose();
	}
}
