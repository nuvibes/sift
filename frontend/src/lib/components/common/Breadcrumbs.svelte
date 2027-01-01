<script lang="ts" module>
	import type { DesignEntry } from '$lib/design/entry';

	export const design = {
		name: 'Breadcrumbs',
		category: 'composition',
		role: 'the trail of where this screen sits, each step a real address',
		basis: 'own',
		states: ['one step', 'several steps', 'folded', 'in the top bar', 'short of room']
	} satisfies DesignEntry;

	export interface Crumb {
		label: string;
		href?: string;
	}

	export type Fold = 'none' | 'middle';

	export const FOLDS_AT = 4;

	export function folding(
		crumbs: Crumb[],
		fold: Fold
	): { before: Crumb[]; folded: Crumb[]; after: Crumb[] } {
		if (fold === 'middle' && crumbs.length >= FOLDS_AT) {
			return { before: crumbs.slice(0, 1), folded: crumbs.slice(1, -2), after: crumbs.slice(-2) };
		}
		return { before: crumbs, folded: [], after: [] };
	}
</script>

<script lang="ts">
	/* WHY NOT BITS-UI: there is no breadcrumb in it, and there is nothing for one to do. */

	import Icon from '$lib/components/Icon.svelte';
	import ContextMenuItem from '$lib/components/common/ContextMenuItem.svelte';
	import MenuButton from '$lib/components/common/MenuButton.svelte';
	import Tooltip from '$lib/components/common/Tooltip.svelte';
	import { returnTo } from '$lib/shell/navigation.svelte';

	interface Props {
		crumbs: Crumb[];
		fit?: boolean;
	}

	let { crumbs, fit = false }: Props = $props();

	const parts = $derived(folding(crumbs, crumbs.length >= FOLDS_AT ? 'middle' : 'none'));

	const whole = $derived(crumbs.map((one) => one.label).join(' \u203a '));
</script>

{#snippet step(crumb: Crumb, here: boolean)}
	{#if here || !crumb.href}
		<span class="here" aria-current={here ? 'page' : undefined}>{crumb.label}</span>
	{:else}
		<a href={crumb.href} onclick={(event) => returnTo(event, crumb.href ?? '')}>
			{crumb.label}
		</a>
	{/if}
{/snippet}

{#snippet separator()}
	<span class="chevron" aria-hidden="true"><Icon name="chevron_right" size={16} /></span>
{/snippet}

{#snippet trail()}
	<nav class="crumbs" class:fit aria-label="Breadcrumb">
		<ol>
			{#each parts.before as crumb, at (`b-${at}-${crumb.label}`)}
				<li>
					{#if at > 0}{@render separator()}{/if}
					{@render step(crumb, parts.folded.length === 0 && at === crumbs.length - 1)}
				</li>
			{/each}
			{#if parts.folded.length > 0}
				<li>
					{#if parts.before.length > 0}{@render separator()}{/if}
					<MenuButton label="Show the pages in between">
						{#snippet trigger({ props })}
							<Tooltip label="Show the pages in between" placement="bottom">
								<button
									{...props}
									type="button"
									class="fold"
									aria-label="Show the pages in between"
								>
									<Icon name="more_horiz" size={16} />
								</button>
							</Tooltip>
						{/snippet}
						{#each parts.folded as crumb, at (`f-${at}-${crumb.label}`)}
							{#if crumb.href}
								<ContextMenuItem
									label={crumb.label}
									href={crumb.href}
									onfollow={(event) => returnTo(event, crumb.href ?? '')}
								/>
							{:else if parts.after.length === 0 && at === parts.folded.length - 1}
								<ContextMenuItem label={crumb.label} disabled onselect={() => {}} />
							{/if}
						{/each}
					</MenuButton>
				</li>
				{#each parts.after as crumb, at (`a-${at}-${crumb.label}`)}
					<li>
						{@render separator()}
						{@render step(crumb, at === parts.after.length - 1)}
					</li>
				{/each}
			{/if}
		</ol>
	</nav>
{/snippet}

{#if crumbs.length > 1}
	{#if fit}
		<Tooltip label={whole} placement="bottom" stretch shrinks staysOnPress>
			{@render trail()}
		</Tooltip>
	{:else}
		{@render trail()}
	{/if}
{/if}

<style>
	.crumbs ol {
		display: flex;
		align-items: center;
		flex-wrap: wrap;
		gap: var(--space-1);
		margin: 0 0 0 calc(-1 * var(--space-1));
		padding: 0;
		list-style: none;
	}

	.crumbs.fit {
		flex: 1 1 auto;
		min-inline-size: 0;
	}

	.crumbs.fit ol {
		display: block;
		overflow: hidden;
		white-space: nowrap;
		text-overflow: ellipsis;
		font: var(--text-body-sm);
		color: var(--sift-ink-3);
		padding-block: var(--space-1);
		margin-inline-start: 0;
	}

	.crumbs.fit li {
		display: inline;
	}

	.crumbs.fit .chevron,
	.crumbs.fit li :global(.wrap) {
		vertical-align: middle;
	}

	.crumbs.fit .chevron {
		margin-inline: var(--space-1);
	}

	li {
		display: flex;
		align-items: center;
		gap: var(--space-1);
		flex: none;
		font: var(--text-body-sm);
		color: var(--sift-ink-3);
	}

	.chevron {
		display: inline-flex;
	}

	a {
		color: var(--sift-ink-3);
		text-decoration: none;
		border-radius: var(--radius-sm);
		padding-inline: var(--space-1);
		white-space: nowrap;
		overflow: hidden;
		text-overflow: ellipsis;
		transition: color var(--dur-instant) var(--ease);
	}

	a:hover {
		color: var(--sift-ink);
		text-decoration: underline;
	}

	@media (max-width: 767px), (pointer: coarse) and (max-height: 500px) and (max-width: 1023px) {
		a,
		.fold {
			padding-block: calc((var(--touch-target) - 1lh) / 2);
			margin-block: calc((1lh - var(--touch-target)) / 2);
		}
	}

	a:focus-visible,
	.fold:focus-visible {
		outline: none;
		box-shadow: var(--focus-ring);
	}

	.fold {
		display: inline-flex;
		align-items: center;
		justify-content: center;
		padding: 0 var(--space-1);
		border: 0;
		border-radius: var(--radius-sm);
		background: none;
		color: var(--sift-ink-3);
		font: inherit;
		cursor: pointer;
		transition:
			color var(--dur-instant) var(--ease),
			background var(--dur-instant) var(--ease);
	}

	.fold:hover,
	.fold[data-state='open'] {
		color: var(--hover-ink);
		background-color: color-mix(in srgb, currentColor var(--layer-hover), transparent);
	}

	.here {
		color: var(--sift-ink);
		padding-inline: var(--space-1);
		white-space: nowrap;
		overflow: hidden;
		text-overflow: ellipsis;
	}
</style>
