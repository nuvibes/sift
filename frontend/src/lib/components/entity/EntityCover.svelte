<script lang="ts">
	import Icon from '$lib/components/Icon.svelte';
	import Avatar from '$lib/components/common/Avatar.svelte';
	import Pressable from '$lib/components/common/Pressable.svelte';
	import type { IconName } from '$lib/design/icons';
	import { momentary } from '$lib/tips/greyed';

	interface Props {
		name: string;
		picture: string | null;
		insteadOf: string | null;
		mark: boolean;
		glyph?: IconName;
		editing: boolean;
		mayEdit: boolean;
		onpicture?: () => void;
		onremove?: () => void;
		onreframe?: () => void;
		removing: boolean;
		onenlarge: () => void;
		small?: boolean;
	}

	let {
		name,
		picture,
		insteadOf,
		mark,
		glyph = undefined,
		editing,
		mayEdit,
		onpicture,
		onremove,
		onreframe,
		removing,
		onenlarge,
		small = false
	}: Props = $props();
</script>

<div class="cover" class:editing class:small>
	<Avatar
		src={picture}
		instead={insteadOf}
		{name}
		shape={small ? 'face' : 'portrait'}
		{mark}
		{glyph}
	/>

	{#if mayEdit && onpicture}
		<Pressable
			feedback="wash"
			radius="full"
			class="pencil"
			onclick={onpicture}
			aria-label="Change the picture"
		>
			<Icon name="edit" size={20} />
		</Pressable>
	{/if}
	{#if onremove}
		<Pressable
			feedback="wash"
			radius="full"
			class="remove-cover"
			onclick={onremove}
			disabled={momentary(removing)}
			aria-label="Remove the cover"
		>
			<Icon name="delete" size={20} />
		</Pressable>
	{/if}
	{#if onreframe}
		<Pressable
			feedback="wash"
			radius="full"
			class="reframe"
			onclick={onreframe}
			aria-label="Reframe the cover"
		>
			<Icon name="crop" size={20} />
		</Pressable>
	{/if}
	{#if picture && !editing}
		<Pressable
			feedback="none"
			radius="lg"
			class="enlarge"
			onclick={onenlarge}
			aria-label="See the picture of {name} full size"
		>
			<span class="reach"></span>
		</Pressable>
	{/if}
</div>

<style>
	.cover {
		position: relative;
		aspect-ratio: 3 / 4;
		border-radius: var(--radius-lg);
		overflow: hidden;
		background: var(--sift-surface-3);
		border: 1px solid var(--sift-line);
	}

	.cover.small {
		aspect-ratio: 1;
	}

	.cover :global(.enlarge) {
		position: absolute;
		inset: 0;
		padding: 0;
		background: transparent;
		cursor: zoom-in;
	}

	.reach {
		display: block;
		inline-size: 100%;
		block-size: 100%;
	}

	.cover :global(.pencil),
	.cover :global(.remove-cover),
	.cover :global(.reframe) {
		position: absolute;
		inset-block-end: var(--space-2);
		inset-inline-end: var(--space-2);
		display: grid;
		place-items: center;
		inline-size: var(--control-height);
		block-size: var(--control-height);
		border: 1px solid var(--sift-line);
		background: var(--sift-scrim);
		backdrop-filter: blur(var(--blur-glass));
		color: var(--sift-ink);
		z-index: 1;
		opacity: 0;
		transition: opacity var(--dur-fast) var(--ease);
	}

	.cover :global(.pencil:hover:not(:disabled)),
	.cover :global(.remove-cover:hover:not(:disabled)),
	.cover :global(.reframe:hover:not(:disabled)) {
		background: color-mix(in srgb, currentColor var(--layer-hover), var(--sift-scrim));
	}

	.cover :global(.pencil:active:not(:disabled)),
	.cover :global(.remove-cover:active:not(:disabled)),
	.cover :global(.reframe:active:not(:disabled)) {
		background: color-mix(in srgb, currentColor var(--layer-pressed), var(--sift-scrim));
	}

	.cover:hover :global(.pencil),
	.cover :global(.pencil:focus-visible) {
		opacity: 1;
	}

	.cover :global(.remove-cover) {
		inset-inline-start: var(--space-2);
		inset-inline-end: auto;
	}

	.cover:hover :global(.remove-cover),
	.cover :global(.remove-cover:focus-visible),
	.cover.editing :global(.remove-cover) {
		opacity: 1;
	}

	.cover :global(.reframe) {
		inset-inline-end: calc(var(--space-2) * 2 + 2.25rem);
	}

	.cover:hover :global(.reframe),
	.cover :global(.reframe:focus-visible),
	.cover.editing :global(.reframe) {
		opacity: 1;
	}

	.cover.editing :global(.pencil) {
		opacity: 1;
	}
</style>
