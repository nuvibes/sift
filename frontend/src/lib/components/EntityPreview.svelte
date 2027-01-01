<script lang="ts" module>
	import { entityPicture, type CoverOf } from '$lib/entity/entity-picture';

	export { entityPicture, type CoverOf };
</script>

<script lang="ts">
	/* WHY NOT BITS-UI: the behaviour is the library's, one level down. */
	import { untrack } from 'svelte';
	import LinkPreview from '$lib/components/common/LinkPreview.svelte';
	import Avatar from '$lib/components/common/Avatar.svelte';
	import Skeleton from '$lib/components/common/Skeleton.svelte';
	import Tooltip from '$lib/components/common/Tooltip.svelte';
	import Icon from '$lib/components/Icon.svelte';
	import EntityCounts from '$lib/components/entity/EntityCounts.svelte';
	import EnrichmentMarks from '$lib/components/entity/EnrichmentMarks.svelte';
	import { api } from '$lib/api/client';
	import { reloadOnLibraryChange } from '$lib/library/changes.svelte';
	import {
		madeByGlyph,
		madeBySaid,
		makerOf,
		sourcesOf,
		type LinkSubject,
		type Maker
	} from '$lib/entity/enrich.svelte';
	import type { components } from '$lib/api/schema';
	import type { NameOrigin } from '$lib/people/origin';
	import {
		loadCounts,
		pageOf,
		tabsFor,
		type EntityKind,
		type RelatedKind
	} from '$lib/entity/related.svelte';

	interface Props {
		kind: EntityKind;
		id: string;
		name: string;
		cover?: CoverOf;
		onThisFile?: NameOrigin | null;
		children: import('svelte').Snippet<[{ props: Record<string, unknown> }]>;
	}

	let { kind, id, name, cover, onThisFile = null, children }: Props = $props();

	const href = $derived(pageOf(kind, id));
	const picture = $derived(entityPicture(kind, id, name, cover));

	let counts = $state<Partial<Record<RelatedKind, number>> | null>(null);

	let enrichedBy = $state<readonly { name: string; box: string | null }[]>([]);

	let madeBy = $state<Maker | null>(null);

	const LINKABLE: readonly EntityKind[] = ['person', 'site', 'tag'];

	let pmvCreator = $state(false);

	const tabs = $derived(tabsFor(kind, id, href, counts ?? {}));

	const about = $derived(`${kind}:${id}`);

	let showing = false;

	$effect(() => {
		void about;
		untrack(() => {
			counts = null;
			enrichedBy = [];
			madeBy = null;
			pmvCreator = false;
			if (showing) ask();
		});
	});

	reloadOnLibraryChange(() => {
		if (showing) ask();
	});

	function opened(open: boolean): void {
		showing = open;
		if (open && counts === null) ask();
	}

	function ask(): void {
		const wanted = id;
		void loadCounts(kind, id).then((found) => {
			if (wanted === id) counts = found;
		});
		if (kind === 'person') {
			void api
				.get<components['schemas']['PersonView']>(`/people/${id}`)
				.then((person) => {
					if (wanted === id) pmvCreator = person.pmv_creator;
				})
				.catch(() => {});
		}
		void makerOf(kind, id).then((held) => {
			if (wanted === id) madeBy = held;
		});
		if (!LINKABLE.includes(kind)) return;
		void sourcesOf(kind as LinkSubject, id).then((held) => {
			if (wanted !== id) return;
			enrichedBy = held.links.map((one) => ({ name: one.box_name, box: one.box_slug }));
		});
	}
</script>

<LinkPreview onOpenChange={opened}>
	{#snippet trigger({ props })}
		{@render children({ props })}
	{/snippet}

	{#snippet card()}
		<div class="who">
			<a class="face" {href} aria-label={name}>
				<Avatar
					src={picture.src}
					instead={picture.instead}
					{name}
					glyph={picture.glyph}
					shape="face"
					decorative
				/>
			</a>
			<div class="title">
				<div class="said">
					<a class="name" {href}>{name}</a>
					{#if pmvCreator}
						<Tooltip label="PMV creator" placement="top">
							<span class="verified">
								<Icon name="cinematic_blur" size={16} label="PMV creator" />
							</span>
						</Tooltip>
					{/if}
					<EnrichmentMarks
						sources={enrichedBy.map((one) => ({ via: 'stash', name: one.name, box: one.box }))}
					/>
				</div>
				{#if madeBy}
					<p class="made-by">
						{#if madeBy.box_name}
							<EnrichmentMarks
								said="created"
								sources={[{ via: 'stash', name: madeBy.box_name, box: madeBy.box_slug }]}
							/>
						{:else if madeBy.via && madeByGlyph(madeBy)}
							<EnrichmentMarks
								said="created"
								sources={[{ via: madeBy.via, act: madeBy.act, name: null, box: null }]}
							/>
						{/if}
						<span>{madeBySaid(madeBy)}</span>
					</p>
				{/if}
				{#if onThisFile}
					<p class="made-by">
						<Icon name={onThisFile.icon} size={16} />
						<span>On this file: {onThisFile.label}</span>
					</p>
				{/if}
			</div>
		</div>

		{#if counts === null}
			<div class="bones"><Skeleton lines={2} /></div>
		{:else}
			<div class="counts-gap">
				<EntityCounts {name} cells={tabs.filter((cell) => cell.count !== 0)} />
			</div>
		{/if}
	{/snippet}
</LinkPreview>

<style>
	.counts-gap {
		padding-block-start: var(--space-3);
	}

	.who {
		display: flex;
		align-items: start;
		gap: var(--space-3);
	}

	.title {
		display: flex;
		flex-direction: column;
		min-inline-size: 0;
	}

	.said {
		display: flex;
		align-items: center;
		gap: var(--space-2);
		min-inline-size: 0;
	}

	.face {
		display: block;
		flex: none;
		inline-size: var(--space-12);
		block-size: var(--space-12);
		border-radius: 50%;
		overflow: hidden;
	}

	.verified {
		display: inline-flex;
		align-items: center;
	}

	.name {
		font: var(--text-h2);
		color: var(--sift-ink);
		text-decoration: none;
		overflow: hidden;
		text-overflow: ellipsis;
		white-space: nowrap;
		transition: color var(--dur-instant) var(--ease);
	}

	.name:hover {
		color: var(--sift-accent);
		text-decoration: underline;
	}

	.made-by {
		display: flex;
		align-items: center;
		gap: var(--space-1);
		margin: 0;
		padding-block-start: var(--space-1);
		color: var(--sift-ink-3);
		font: var(--text-body-sm);
	}

	.bones {
		padding-block-start: var(--space-3);
	}
</style>
