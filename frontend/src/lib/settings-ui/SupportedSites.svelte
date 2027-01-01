<script lang="ts">
	/* LIVE: nothing moves it (the Sites Sift can download from are its code, and a new version reloads the window) */
	import { onMount } from 'svelte';
	import Badge from '$lib/components/common/Badge.svelte';
	import Problem from '$lib/components/common/Problem.svelte';
	import Scroller from '$lib/components/common/Scroller.svelte';
	import SectionHeading from '$lib/components/common/SectionHeading.svelte';
	import ShowMore from '$lib/components/common/ShowMore.svelte';
	import { FirstFew } from '$lib/components/common/show-more.svelte';
	import { api, ApiError } from '$lib/api/client';
	import type { components } from '$lib/api/schema';
	import { NEED_BADGE } from '$lib/components/downloads/cookies';
	import { phoneWidth } from '$lib/components/common/phone-width.svelte';
	import { COPY } from './SupportedSites.search';

	type SupportedSite = components['schemas']['SupportedSite'];

	let sites = $state<SupportedSite[]>([]);
	let problem = $state<string | null>(null);
	const steps = new FirstFew(() => sites.length);
	const drawn = $derived(steps.of(sites));

	onMount(() => {
		void (async () => {
			try {
				sites = await api.get<SupportedSite[]>('/supported-sites');
			} catch (error) {
				problem = error instanceof ApiError ? error.message : COPY.unreachable;
			}
		})();
	});
</script>

{#snippet support(site: SupportedSite)}
	{#if site.supported}
		<Badge state="done" label={COPY.supported} />
	{:else}
		<Badge state="canceled" icon="error" label={COPY.routing} />
	{/if}
{/snippet}

{#snippet bulk(site: SupportedSite)}
	{#if site.bulk}
		<Badge state="done" label={COPY.yes} />
	{:else}
		<Badge state="canceled" label={COPY.single} />
	{/if}
{/snippet}

{#snippet cookies(site: SupportedSite)}
	<Badge
		state={NEED_BADGE[site.cookies].state}
		icon={NEED_BADGE[site.cookies].icon}
		label={NEED_BADGE[site.cookies].label}
	/>
	<span class="why">{site.cookies_why}</span>
{/snippet}

{#snippet walls(site: SupportedSite)}
	{#if site.walls.length > 0}
		<ul>
			{#each site.walls as wall, at (`${at}:${wall}`)}
				<li>{wall}</li>
			{/each}
		</ul>
	{:else}
		<span class="untried" aria-label={COPY.nothingRecorded}>—</span>
	{/if}
{/snippet}

<section>
	<SectionHeading id="sites.supported">{COPY.name}</SectionHeading>
	<p class="lede">{COPY.lede}</p>

	<Problem message={problem} />

	{#if sites.length > 0}
		<ul class="answer-key">
			<li>
				<Badge state="done" label={COPY.supported} />
				<span>{COPY.supportedSays}</span>
			</li>
			<li>
				<Badge state="canceled" icon="error" label={COPY.routing} />
				<span>{COPY.routingSays}</span>
			</li>
			<li>
				<Badge state="canceled" label={COPY.single} />
				<span>{COPY.singleSays}</span>
			</li>
			<li>
				<Badge
					state={NEED_BADGE.required.state}
					icon={NEED_BADGE.required.icon}
					label={NEED_BADGE.required.label}
				/>
				<span>{COPY.requiredSays}</span>
			</li>
			<li>
				<Badge
					state={NEED_BADGE.partial.state}
					icon={NEED_BADGE.partial.icon}
					label={NEED_BADGE.partial.label}
				/>
				<span>{COPY.partialSays}</span>
			</li>
			<li>
				<Badge
					state={NEED_BADGE.not_needed.state}
					icon={NEED_BADGE.not_needed.icon}
					label={NEED_BADGE.not_needed.label}
				/>
				<span>{COPY.notNeededSays}</span>
			</li>
		</ul>
		{#if phoneWidth.yes}
			<ul class="site-cards">
				{#each drawn as site (site.key)}
					<li class="site-card">
						<p class="site-name">{site.name}</p>
						<dl class="site-facts">
							<div>
								<dt>{COPY.columns.support}</dt>
								<dd>{@render support(site)}</dd>
							</div>
							<div>
								<dt>{COPY.columns.addresses}</dt>
								<dd class="hosts">{site.hosts.join(', ')}</dd>
							</div>
							<div>
								<dt>{COPY.columns.bulk}</dt>
								<dd>{@render bulk(site)}</dd>
							</div>
							<div>
								<dt>{COPY.columns.cookies}</dt>
								<dd class="cookies">{@render cookies(site)}</dd>
							</div>
							<div>
								<dt>{COPY.columns.issues}</dt>
								<dd class="walls">{@render walls(site)}</dd>
							</div>
						</dl>
					</li>
				{/each}
			</ul>
		{:else}
			<Scroller horizontal>
				<div>
					<table>
						<thead>
							<tr>
								<th scope="col">{COPY.columns.site}</th>
								<th scope="col">{COPY.columns.support}</th>
								<th scope="col">{COPY.columns.addresses}</th>
								<th scope="col">{COPY.columns.bulk}</th>
								<th scope="col">{COPY.columns.cookies}</th>
								<th scope="col">{COPY.columns.issues}</th>
							</tr>
						</thead>
						<tbody>
							{#each drawn as site (site.key)}
								<tr>
									<th scope="row">{site.name}</th>
									<td>{@render support(site)}</td>
									<td class="hosts">{site.hosts.join(', ')}</td>
									<td>{@render bulk(site)}</td>
									<td class="cookies">{@render cookies(site)}</td>
									<td class="walls">{@render walls(site)}</td>
								</tr>
							{/each}
						</tbody>
					</table>
				</div>
			</Scroller>
		{/if}
		<ShowMore of={steps} noun={COPY.noun} />
	{/if}
</section>

<style>
	.answer-key {
		display: grid;
		grid-template-columns: max-content minmax(0, 1fr);
		column-gap: var(--space-3);
		row-gap: var(--space-3);
		margin: 0 0 var(--space-5);
		padding: 0;
		list-style: none;
		font: var(--text-body-sm);
		color: var(--sift-ink-3);
		max-inline-size: var(--reading-measure);
	}

	.answer-key li {
		display: grid;
		grid-column: 1 / -1;
		grid-template-columns: subgrid;
		align-items: baseline;
	}

	.answer-key li > :global(.badge) {
		justify-self: start;
	}

	.lede {
		margin: 0 0 var(--space-3);
	}

	table {
		border-collapse: collapse;
		inline-size: 100%;
		font: var(--text-body-sm);
		color: var(--sift-ink-2);
	}

	th,
	td {
		text-align: start;
		padding: var(--space-2) var(--space-3) var(--space-2) 0;
		border-bottom: 1px solid var(--sift-line);
		white-space: nowrap;
	}

	thead th {
		font: var(--text-label);
		color: var(--sift-ink-3);
	}

	tbody th {
		font: var(--text-body);
		color: var(--sift-ink);
	}

	.hosts {
		white-space: normal;
		max-inline-size: 40ch;
		color: var(--sift-ink-3);
	}

	.untried {
		color: var(--sift-ink-3);
	}

	.cookies {
		white-space: normal;
		max-inline-size: 36ch;
	}

	.why {
		display: block;
		margin-block-start: var(--space-1);
		color: var(--sift-ink-3);
	}

	.walls {
		white-space: normal;
		max-inline-size: 46ch;
	}

	.walls ul {
		margin: 0;
		padding: 0;
		list-style: none;
	}

	.walls li {
		margin-block-end: var(--space-1);
	}

	.site-cards {
		margin: 0;
		padding: 0;
		list-style: none;
		font: var(--text-body-sm);
		color: var(--sift-ink-2);
	}

	.site-card {
		padding-block: var(--space-3);
	}

	.site-card + .site-card {
		border-top: 1px solid var(--sift-line);
	}

	.site-name {
		margin: 0 0 var(--space-2);
		font: var(--text-body);
		color: var(--sift-ink);
	}

	.site-facts {
		display: grid;
		grid-template-columns: max-content minmax(0, 1fr);
		column-gap: var(--space-3);
		row-gap: var(--space-2);
		margin: 0;
	}

	.site-facts > div {
		display: grid;
		grid-column: 1 / -1;
		grid-template-columns: subgrid;
		align-items: baseline;
	}

	.site-facts dt {
		font: var(--text-label);
		color: var(--sift-ink-3);
	}

	.site-facts dd {
		margin: 0;
		min-inline-size: 0;
	}

	.site-facts .hosts,
	.site-facts .cookies,
	.site-facts .walls {
		max-inline-size: none;
	}

	.site-facts .hosts {
		overflow-wrap: anywhere;
	}
</style>
