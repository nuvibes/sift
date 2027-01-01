<script lang="ts">
	import { TILE_ID } from '$lib/components/common/tile-gesture.svelte';
	import { cropUrl, type Sighting } from '$lib/people/faces.svelte';
	import { whenNear } from '$lib/grid/near';
	import { picture } from '$lib/grid/pictures.svelte';

	interface Props {
		faces: Sighting[];
		href?: string;
		label?: string;
		picked?: boolean;
		onpointerdown?: (event: PointerEvent) => void;
		onpointerup?: () => void;
		onclickcapture?: (event: MouseEvent) => void;
		oncontextmenu?: (event: MouseEvent) => void;
		sweepId?: string;
		most?: number;
		across?: 2 | 3 | 6;
		total?: number;
		hold?: boolean;
	}

	let {
		faces,
		href,
		label,
		picked = false,
		onpointerdown,
		onpointerup,
		onclickcapture,
		oncontextmenu,
		sweepId,
		most,
		total,
		across = 6,
		hold = true
	}: Props = $props();

	const sweepable = $derived(sweepId ? { [TILE_ID]: sweepId } : {});

	let near = $state(false);
	const nearing = whenNear(() => (near = true));

	const standing = $derived(Math.max(faces.length, total ?? 0));
	const hidden = $derived(most !== undefined && standing > most ? standing - (most - 1) : 0);
	const shown = $derived(most === undefined ? faces : faces.slice(0, hidden > 0 ? most - 1 : most));
	const holes = $derived(
		most === undefined || !hold
			? []
			: Array.from({ length: most - shown.length - (hidden > 0 ? 1 : 0) })
	);
</script>

{#if href}
	<a
		{...sweepable}
		class="faces"
		class:rows={most !== undefined}
		class:across-2={across === 2}
		class:across-3={across === 3}
		class:picked
		{href}
		aria-label={hidden > 0 ? `${label}, +${hidden.toLocaleString()}` : label}
		{onpointerdown}
		{onpointerup}
		onpointercancel={onpointerup}
		{onclickcapture}
		{oncontextmenu}
		{@attach nearing}
	>
		{#each shown as face (face.track_id)}
			<img alt="" decoding="async" {@attach picture(() => (near ? cropUrl(face) : undefined))} />
		{/each}
		{#if hidden > 0}
			<span class="more">+{hidden.toLocaleString()}</span>
		{/if}
		{#each holes as _hole, at (at)}
			<span class="hole" aria-hidden="true"></span>
		{/each}
	</a>
{:else}
	<div
		class="faces"
		class:rows={most !== undefined}
		class:across-2={across === 2}
		class:across-3={across === 3}
		{@attach nearing}
	>
		{#each shown as face (face.track_id)}
			<img alt="" decoding="async" {@attach picture(() => (near ? cropUrl(face) : undefined))} />
		{/each}
		{#if hidden > 0}
			<span class="more">+{hidden.toLocaleString()}</span>
		{/if}
		{#each holes as _hole, at (at)}
			<span class="hole" aria-hidden="true"></span>
		{/each}
	</div>
{/if}

<style>
	.faces {
		display: grid;
		grid-template-columns: repeat(auto-fill, minmax(3.25rem, 1fr));
		gap: var(--space-1);
	}

	.faces.rows {
		grid-template-columns: repeat(6, minmax(0, 1fr));
	}

	.faces.rows.across-3 {
		grid-template-columns: repeat(3, minmax(0, 1fr));
	}

	.faces.rows.across-2 {
		grid-template-columns: repeat(2, minmax(0, 1fr));
	}

	a.faces {
		border-radius: var(--radius-sm);
		text-decoration: none;
	}

	a.faces:focus-visible {
		outline: none;
		box-shadow: var(--focus-ring);
	}

	a.faces.picked {
		outline: 2px solid var(--sift-accent);
		outline-offset: 2px;
	}

	.faces img,
	.faces .more,
	.faces .hole {
		inline-size: 100%;
		aspect-ratio: 1;
		border-radius: var(--radius-sm);
		object-fit: cover;
		background: var(--sift-surface-3);
	}

	.faces .more {
		display: grid;
		place-items: center;
		color: var(--sift-ink-2);
		font: var(--text-label);
	}

	.faces .hole {
		background: none;
	}
</style>
