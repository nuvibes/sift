<script lang="ts" module>
	export function wallOfTab(tab: string): string {
		return tab === 'files' || tab === 'loops' ? tab : 'cards';
	}
</script>

<script lang="ts" generics="T extends string">
	/* NOT ON THE GALLERY: it draws whatever walls a page hands it, and those walls fetch. */
	import { onDestroy, untrack, type Snippet } from 'svelte';
	import TabLayer from './TabLayer.svelte';

	interface Props {
		tab: T;
		wallOf: (tab: T) => string;
		surface: Snippet<[tab: T, arrived: () => void]>;
	}

	let { tab, wallOf, surface }: Props = $props();

	interface Layer {
		wall: string;
		tab: T;
	}

	let layers = $state<Layer[]>([]);
	const landed = new Set<string>();
	const boxes = new Map<string, HTMLElement>();

	const HOLD_AT_MOST_MS = 1500;
	let timer: ReturnType<typeof setTimeout> | null = null;

	$effect.pre(() => {
		const chosen = tab;
		untrack(() => {
			const wall = wallOf(chosen);
			const current = layers.at(-1);
			if (!current) {
				layers = [{ wall, tab: chosen }];
				return;
			}
			if (current.wall === wall) {
				current.tab = chosen;
				return;
			}
			const held = layers.length > 1 ? layers[0] : null;
			if (held && !landed.has(current.wall)) {
				if (held.wall === wall) {
					held.tab = chosen;
					layers = [held];
					landed.add(wall);
					release();
					return;
				}
				layers = [held, { wall, tab: chosen }];
			} else {
				layers = [current, { wall, tab: chosen }];
			}
			landed.delete(wall);
			if (timer) clearTimeout(timer);
			timer = setTimeout(release, HOLD_AT_MOST_MS);
		});
	});

	function release(): void {
		if (timer) clearTimeout(timer);
		timer = null;
		if (layers.length > 1) layers = layers.slice(-1);
		const shown = layers.at(-1);
		if (shown) landed.add(shown.wall);
	}

	function arrivedOn(wall: string): void {
		landed.add(wall);
		if (layers.at(-1)?.wall !== wall || layers.length < 2) return;
		afterFrames(2, () => {
			const box = boxes.get(wall);
			const moving =
				typeof box?.getAnimations === 'function'
					? box
							.getAnimations({ subtree: true })
							.filter((one) => one.effect?.getComputedTiming().endTime !== Infinity)
							.map((one) => one.finished.catch(() => undefined))
					: [];
			void Promise.all(moving).then(() => {
				if (layers.at(-1)?.wall === wall) release();
			});
		});
	}

	function afterFrames(count: number, then: () => void): void {
		if (count === 0 || typeof requestAnimationFrame !== 'function') return then();
		requestAnimationFrame(() => afterFrames(count - 1, then));
	}

	function holding(element: HTMLElement, wall: string) {
		boxes.set(wall, element);
		return () => {
			if (boxes.get(wall) === element) boxes.delete(wall);
		};
	}

	onDestroy(() => {
		if (timer) clearTimeout(timer);
	});
</script>

<div class="hold">
	{#each layers as layer, at (layer.wall)}
		{@const held = at < layers.length - 1}
		<div
			class="layer"
			class:held
			inert={held}
			aria-hidden={held || undefined}
			{@attach (element: HTMLElement) => holding(element, layer.wall)}
		>
			<TabLayer {held}>{@render surface(layer.tab, () => arrivedOn(layer.wall))}</TabLayer>
		</div>
	{/each}
</div>

<style>
	.hold {
		flex: 1;
		display: grid;
		grid-template: minmax(0, 1fr) / minmax(0, 1fr);
		min-block-size: 0;
	}

	.layer {
		grid-area: 1 / 1;
		display: flex;
		flex-direction: column;
		min-block-size: 0;
		min-inline-size: 0;
	}

	.layer.held {
		z-index: 1;
		background: var(--sift-bg);
	}

	.layer.held :global(.frame-body-slot) {
		opacity: 0.6;
		transition: opacity var(--dur-base) var(--ease) var(--dur-fast);
	}
</style>
