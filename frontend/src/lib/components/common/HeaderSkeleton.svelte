<script lang="ts" module>
	import type { DesignEntry } from '$lib/design/entry';

	export const design = {
		name: 'HeaderSkeleton',
		category: 'composition',
		role: 'the head of a detail page before it arrives: picture, name, facts and tabs',
		basis: 'composes:Skeleton',
		states: ['whole', 'small, as a phone draws it', 'put away', 'its tabs alone']
	} satisfies DesignEntry;
</script>

<script lang="ts">
	/* WHY NOT BITS-UI: there is no skeleton in it, and nothing here is pressed. */

	/* `EntityHeader`'s own boxes with nothing in them, then the strip of tabs under it. */
	import Icon from '$lib/components/Icon.svelte';
	import type { IconName } from '$lib/design/icons';

	import Skeleton from './Skeleton.svelte';

	interface Props {
		/** The kind's glyph, known before the name is. */
		icon?: IconName;
		/** `small` is a phone's: the picture beside the name. `away` leaves the title and the tabs,
		 * and `tabs` leaves only them, for a page that knows the rest. */
		look?: 'whole' | 'small' | 'away' | 'tabs';
		/** How many tabs stand under it. */
		tabs?: number;
		/** The box that narrows what is under the tabs, on their line or on a phone's next. */
		box?: boolean;
		/** The page keeps something under the picture, which holds a gap even when empty. */
		under?: boolean;
	}

	let { icon, look = 'whole', tabs = 6, box = false, under = false }: Props = $props();
</script>

{#snippet facts()}
	<div class="facts">
		{#if look === 'whole'}<span class="bone chip"><Skeleton shape="block" fill /></span>{/if}
		<span class="said"><Skeleton /></span>
		<span class="bone marks"><Skeleton shape="block" fill /></span>
		{#if look === 'whole'}<span class="said long"><Skeleton /></span>{/if}
	</div>
{/snippet}

{#if look !== 'tabs'}
	<div class={look} class:under aria-hidden="true">
		{#if look === 'small'}<div class="bone picture"><Skeleton shape="block" fill /></div>{/if}
		<div class="title">
			{#if icon && look !== 'small'}<Icon name={icon} size={20} />{/if}
			<span class="name"><Skeleton shape="block" fill /></span>
			{#if look !== 'small'}
				<span class="bone press"><Skeleton shape="block" fill /></span>
				<span class="bone press"><Skeleton shape="block" fill /></span>
			{/if}
		</div>
		{#if look === 'whole'}
			<div class="hero">
				<div class="bone picture"><Skeleton shape="block" fill /></div>
				{@render facts()}
			</div>
		{:else if look === 'small'}
			{@render facts()}
		{/if}
	</div>
{/if}

{#if tabs > 0}
	<div class="strip" class:alone={look === 'tabs'} aria-hidden="true">
		<div class="tabs">
			{#each Array.from({ length: tabs }, (_, at) => at) as at (at)}
				<span class="tab"><Skeleton /></span>
			{/each}
		</div>
		{#if box}<span class="bone box"><Skeleton shape="block" fill /></span>{/if}
	</div>
{/if}

<style>
	.bone,
	.name {
		display: block;
		flex: none;
		border-radius: var(--radius-md);
	}

	.title {
		display: flex;
		align-items: center;
		gap: var(--space-2);
		min-block-size: var(--control-height);
		color: var(--sift-ink-3);
		font: var(--text-display);
	}

	/* The name gives way before a press is cut at a narrow window's edge. */
	.name {
		flex: 0 1 auto;
		min-inline-size: var(--space-12);
		inline-size: calc(4 * var(--space-12));
		block-size: var(--space-6);
	}

	.hero {
		display: grid;
		grid-template-columns: var(--entity-cover-width) minmax(0, 24rem);
		gap: var(--space-6);
		padding-block-start: var(--space-3);
	}

	.picture {
		aspect-ratio: 3 / 4;
		border-radius: var(--radius-lg);
	}

	.facts {
		display: flex;
		flex-direction: column;
		gap: var(--space-3);
		min-inline-size: 0;
	}

	.chip {
		inline-size: calc(2 * var(--space-12));
		block-size: var(--chip-height);
		border-radius: var(--radius-full);
	}

	.said {
		display: grid;
		align-items: center;
		inline-size: 35%;
		block-size: 1lh;
		font: var(--text-body-sm);
	}

	.long {
		inline-size: 55%;
	}

	.marks {
		inline-size: calc(2 * var(--space-8));
		block-size: var(--space-6);
	}

	.small {
		display: grid;
		grid-template-columns: 68px minmax(0, 1fr);
		grid-template-areas:
			'picture title'
			'picture facts';
		column-gap: var(--space-3);
	}

	.small .picture {
		grid-area: picture;
		align-self: start;
		aspect-ratio: 1;
	}

	.small .title {
		grid-area: title;
	}

	.small .facts {
		grid-area: facts;
		flex-direction: row;
		align-items: center;
	}

	.press {
		inline-size: calc(2 * var(--space-10));
		block-size: var(--control-height);
	}

	.name + .press {
		margin-inline-start: auto;
	}

	.under .hero {
		padding-block-end: var(--space-3);
	}

	.strip {
		display: flex;
		align-items: center;
		gap: var(--space-3);
		margin-block-start: var(--above-gap);
	}

	.box {
		inline-size: calc(4 * var(--space-12) + var(--space-4));
		block-size: var(--control-height);
	}

	/* As tall as the words of a strip, inside a row that has a height of its own. */
	.alone {
		flex: 1 0 auto;
		margin-block-start: 0;
	}

	.alone .tabs {
		block-size: calc(var(--control-height) - var(--space-2));
	}

	.tabs {
		display: flex;
		flex: 1;
		align-items: center;
		gap: var(--space-4);
		min-inline-size: 0;
		block-size: var(--control-height);
		overflow: hidden;
		font: var(--text-h2);
	}

	.tab {
		flex: none;
		inline-size: var(--space-12);
	}

	.tab:nth-child(3n + 2) {
		inline-size: calc(1.5 * var(--space-12));
	}

	/* On a phone the box has the line under the tabs. */
	@media (max-width: 767px), (pointer: coarse) and (max-height: 500px) and (max-width: 1023px) {
		.strip {
			flex-direction: column;
			align-items: stretch;
		}

		.tabs,
		.alone .tabs {
			flex: none;
			block-size: calc(var(--control-height) - var(--space-5));
		}

		/* The marks' press reaches past the line, as the page's own does. */
		.small .facts {
			block-size: var(--control-height);
			margin-block-end: calc(-1 * var(--space-3));
		}

		.alone {
			flex-basis: 100%;
		}

		.box {
			inline-size: 100%;
		}
	}
</style>
