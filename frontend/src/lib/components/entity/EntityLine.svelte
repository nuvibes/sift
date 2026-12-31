<script lang="ts">
	/* NOT ON THE GALLERY: it is the inside of an `EntityCard` a phone's wall draws as a row; the
	   card owns the gestures, the menu and the drop, so it means nothing outside one. */

	/*
	 * One thing as a row: its picture (or its glyph), the whole name, a quiet line and a chevron.
	 * The link covers the row, so nothing else in it is pressed: the heart and the marks are said,
	 * and are changed from the thing's page or by picking the row.
	 */
	import Icon from '$lib/components/Icon.svelte';
	import { Avatar, Pressable, SharingMark } from '$lib/components/common';
	import PickMark, { type PickPurpose } from '$lib/components/common/PickMark.svelte';
	import type { IconName } from '$lib/design/icons';

	interface Props {
		href: string;
		name: string;
		src?: string | null;
		instead?: string | null;
		/** A logo, shown whole. See `Avatar.mark`. */
		mark?: boolean;
		glyph?: IconName;
		/** The quiet line under the name. */
		said: string;
		/** What it is, in the sharing mark's words. */
		what?: string;
		shared?: boolean;
		restricted?: boolean;
		shared_here?: boolean;
		restricted_here?: boolean;
		guests_off?: boolean;
		hidden?: boolean;
		pinned?: boolean;
		favorite?: boolean;
		pmvCreator?: boolean;
		selected?: boolean;
		/** What a press does in place of opening it, and what that is called. */
		press?: { called: string; run: () => void; on?: boolean };
		purpose?: PickPurpose | null;
	}

	let {
		href,
		name,
		src = null,
		instead = null,
		mark = false,
		glyph,
		said,
		what,
		shared = false,
		restricted = false,
		shared_here,
		restricted_here,
		guests_off = false,
		hidden = false,
		pinned = false,
		favorite = false,
		pmvCreator = false,
		selected = false,
		press,
		purpose = null
	}: Props = $props();
</script>

<span class="round" class:logo={mark}>
	<Avatar {src} {instead} {name} {mark} {glyph} lazy />
	{#if purpose}<PickMark {purpose} />{/if}
</span>

<span class="words">
	{#if press}
		<Pressable
			class="name"
			feedback="none"
			radius="sm"
			aria-pressed={press.on}
			aria-label={press.called}
			onclick={press.run}
		>
			{name}
		</Pressable>
	{:else}
		<a {href} class="name">{name}</a>
	{/if}
	<span class="second">
		<span class="said">{said}</span>
		{#if favorite}<Icon name="favorite" size={14} filled label="Favorite" />{/if}
		<SharingMark
			{what}
			{shared}
			{restricted}
			{shared_here}
			{restricted_here}
			{guests_off}
			{hidden}
		/>
		{#if pinned}<Icon name="keep" size={14} label="Pinned to the top" />{/if}
		{#if pmvCreator}<Icon name="cinematic_blur" size={14} label="PMV creator" />{/if}
	</span>
</span>

<span class="onward" class:selected>
	<Icon name={selected ? 'check' : 'chevron_right'} size={20} />
</span>

<style>
	.round {
		position: relative;
		flex: none;
		inline-size: var(--touch-target);
		block-size: var(--touch-target);
		border-radius: var(--radius-full);
		overflow: hidden;
	}

	/* A logo is drawn to its own edges, which a round would cut. */
	.round.logo {
		border-radius: var(--radius-md);
	}

	/* The letter and the glyph are a share of a card's picture, too small in a round this size. */
	.round :global(.monogram),
	.round :global(.monogram .icon) {
		font-size: 45cqi;
	}

	.words {
		flex: 1;
		min-inline-size: 0;
		display: flex;
		flex-direction: column;
		align-items: flex-start;
	}

	/* The whole name: a long one takes a second line before it is cut. */
	.words :global(.name) {
		position: static;
		display: -webkit-box;
		-webkit-box-orient: vertical;
		-webkit-line-clamp: 2;
		line-clamp: 2;
		max-inline-size: 100%;
		overflow: hidden;
		overflow-wrap: anywhere;
		color: var(--sift-ink);
		font: var(--text-body);
		text-align: start;
		text-decoration: none;
	}

	/* The press is the row, so the row wears the ring. */
	.words :global(.name:focus-visible) {
		outline: none;
		box-shadow: none;
	}

	.words :global(.name)::after {
		content: '';
		position: absolute;
		inset: 0;
		border-radius: var(--radius-sm);
	}

	.words :global(.name:focus-visible)::after {
		box-shadow: var(--focus-ring);
	}

	.second {
		display: flex;
		align-items: center;
		gap: var(--space-2);
		max-inline-size: 100%;
		color: var(--sift-ink-3);
		font: var(--text-label);
	}

	.said {
		min-inline-size: 0;
		overflow: hidden;
		text-overflow: ellipsis;
		white-space: nowrap;
	}

	.onward {
		display: inline-flex;
		flex: none;
		color: var(--sift-ink-3);
	}

	.onward.selected {
		color: var(--sift-accent);
	}
</style>
