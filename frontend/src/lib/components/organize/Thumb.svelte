<script lang="ts">
	import { thumbUrl } from '$lib/entity/art';
	import Icon from '$lib/components/Icon.svelte';
	import { cropUrl, blankOnRefusal } from '$lib/people/faces.svelte';
	import type { IconName } from '$lib/design/icons';
	import { whenNear } from '$lib/grid/near';
	import { picture } from '$lib/grid/pictures.svelte';

	interface Props {
		kind: string;
		id: string;
		href?: string | null;
		onclick?: (event: MouseEvent) => void;
		art?: string | null;
		onmissing?: () => void;
		standIn?: IconName;
		fit?: 'strip' | 'whole';
		concealed?: boolean;
	}

	let {
		kind,
		id,
		href = null,
		art = null,
		onclick,
		onmissing,
		standIn,
		fit = 'strip',
		concealed = false
	}: Props = $props();

	let lost = $state(false);

	function refused(event: Event): void {
		blankOnRefusal(event);
		if (onmissing) onmissing();
		else lost = true;
	}

	let near = $state(false);
	const nearing = whenNear(() => (near = true));

	const src = $derived(
		kind === 'asset'
			? thumbUrl({ id, art, concealed })
			: kind === 'face'
				? cropUrl({ track_id: id, art })
				: null
	);
</script>

{#if standIn}
	<span class="stand-in" aria-hidden="true"><Icon name={standIn} size={20} /></span>
{:else if lost && fit === 'strip' && !href}
	<span class="stand-in" aria-hidden="true"><Icon name="hide_image" size={20} /></span>
{:else if src && href}
	<a {href} {onclick} aria-label="Open the page for this picture">
		{#if lost && fit === 'strip'}
			<span class="stand-in" aria-hidden="true"><Icon name="hide_image" size={20} /></span>
		{:else}
			<img
				class:whole={fit === 'whole'}
				alt=""
				decoding="async"
				onerror={refused}
				{@attach nearing}
				{@attach picture(() => (near ? src : undefined))}
			/>
		{/if}
	</a>
{:else if src}
	<img
		class:whole={fit === 'whole'}
		alt=""
		decoding="async"
		onerror={refused}
		{@attach nearing}
		{@attach picture(() => (near ? src : undefined))}
	/>
{/if}

<style>
	a {
		display: block;
		border-radius: var(--radius-sm);
	}

	a:focus-visible {
		outline: none;
		box-shadow: var(--focus-ring);
	}

	img,
	.stand-in {
		width: 44px;
		height: 44px;
		border-radius: var(--radius-sm);
		object-fit: cover;
		background: var(--sift-surface-3);
	}

	img.whole {
		display: block;
		inline-size: 100%;
		block-size: auto;
		aspect-ratio: 1 / 1;
		object-fit: contain;
	}

	.stand-in {
		display: grid;
		place-items: center;
		flex: none;
		color: var(--sift-ink-3);
	}
</style>
