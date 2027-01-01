<script lang="ts">
	import Button from '$lib/components/common/Button.svelte';
	import Tooltip from '$lib/components/common/Tooltip.svelte';
	import Note from '$lib/components/common/Note.svelte';
	import Scroller from '$lib/components/common/Scroller.svelte';
	import Fold from '$lib/components/common/Fold.svelte';
	import { SideScroll } from '$lib/components/common/side-scroll.svelte';
	import Tile from '$lib/components/Tile.svelte';
	import { showStranger } from '$lib/player/asset-view';
	import { thumbUrl } from '$lib/entity/art';
	import { canPreview, HoverPreviews } from '$lib/grid/hover-preview.svelte';
	import { aspectOf } from '$lib/grid/justify';
	import {
		SEMANTIC_ENABLED_KEY,
		type SimilarItem,
		type SimilarPage
	} from '$lib/search/semantic.svelte';
	import { lookalikes } from '$lib/player/lookalikes';
	import SettingLink from '$lib/components/common/SettingLink.svelte';
	import { session } from '$lib/shell/session.svelte';
	import { fetchSettingValues } from '$lib/settings-ui/settings';
	import { settingChanges, whenChanged } from '$lib/library/changes.svelte';
	import { likeWall } from '$lib/search/like';
	import { onDestroy, onMount, untrack } from 'svelte';

	interface Props {
		id: string;
		cannotCompare?: string | null;
	}

	let { id, cannotCompare = null }: Props = $props();

	const TALL = 96;

	let page = $state<SimilarPage | null>(null);

	const strip = new SideScroll();

	$effect(() => strip.watch());

	const previews = new HoverPreviews();
	onDestroy(() => previews.dispose());

	const heldId = $derived(id);

	const SEEN_AHEAD = '0px 0px 300px 0px';
	let seen = $state(typeof IntersectionObserver === 'undefined');

	function watchSeen(element: Element): (() => void) | undefined {
		if (typeof IntersectionObserver === 'undefined') return undefined;
		const observer = new IntersectionObserver(
			(entries) => (seen = entries[entries.length - 1].isIntersecting),
			{ rootMargin: SEEN_AHEAD }
		);
		observer.observe(element);
		return () => observer.disconnect();
	}

	let askedFor: string | null = null;

	let asking: AbortController | null = null;
	onDestroy(() => asking?.abort());

	$effect(() => {
		const asked = heldId;
		untrack(() => {
			if (askedFor === asked) return;
			page = null;
			askedFor = null;
			asking?.abort();
			asking = null;
		});
		if (!seen || askedFor === asked) return;
		askedFor = asked;
		const call = (asking = new AbortController());
		void (async () => {
			try {
				const found = await lookalikes(asked, call.signal);
				if (asked === heldId) page = found;
			} catch {
				if (asked === heldId && !call.signal.aborted) page = null;
			}
		})();
	});

	const items = $derived<SimilarItem[]>(page?.items ?? []);

	let smartOff = $state(false);

	async function readSwitch() {
		if (!session.isAdmin) return;
		try {
			smartOff = (await fetchSettingValues()).get(SEMANTIC_ENABLED_KEY) === false;
		} catch {
			smartOff = false;
		}
	}

	onMount(() => void readSwitch());
	whenChanged(settingChanges, () => void readSwitch());

	const saySwitchOff = $derived(smartOff && page?.tier === 'matches' && items.length > 0);

	const answeredBy = $derived(
		page?.tier === 'looks'
			? 'Files Smart Search found that look similar.'
			: 'Files that look almost identical.'
	);
</script>

{#snippet arrow(way: -1 | 1, name: 'chevron_left' | 'chevron_right', words: string)}
	<Tooltip label={words}>
		<Button
			tone="ghost"
			icon={name}
			iconSize={16}
			tall
			aria-label={words}
			onclick={() => strip.nudge(way)}
			onpointerenter={() => strip.nudge(way)}
			onpointerleave={strip.stop}
			onpointerdown={() => strip.nudge(way)}
			onpointerup={strip.stop}
		/>
	</Tooltip>
{/snippet}

<span class="watch" aria-hidden="true" {@attach watchSeen}
></span>{#if cannotCompare || items.length > 0}
	<section class="similar">
		<Fold
			section
			weight={450}
			summary="Similar to this"
			href={likeWall(id)}
			tip={answeredBy}
			remember="sift.file.fold.similar"
		>
			{#if cannotCompare}
				<Note tone="caution">Sift couldn't process this file, so it can't find similar ones.</Note>
			{/if}
			{#if saySwitchOff}
				<Note>
					Smart Search is off, so this only shows files that look almost identical.
					<SettingLink section="semantic" setting={SEMANTIC_ENABLED_KEY}>
						Turn on Smart Search
					</SettingLink>
				</Note>
			{/if}
			{#if items.length > 0}
				<div class="strip">
					{#if strip.canBack}{@render arrow(-1, 'chevron_left', 'Earlier lookalikes')}{/if}
					<Scroller horizontal onviewport={strip.take}>
						<ul>
							{#each items as item (item.id)}
								<li>
									<Tile
										{item}
										width={Math.round(TALL * aspectOf(item))}
										height={TALL}
										thumbSrc={thumbUrl(item)}
										previewSrc={previews.srcFor(item.id)}
										playing={previews.playing(item.id)}
										onopen={(opened) =>
											showStranger(
												opened,
												id,
												item.media_type === 'video' || item.media_type === 'gif'
											)}
										onhover={(_id, hovering) => previews.enter(item, hovering, canPreview(item))}
									/>
								</li>
							{/each}
						</ul>
					</Scroller>
					{#if strip.canOn}{@render arrow(1, 'chevron_right', 'Later lookalikes')}{/if}
				</div>
			{/if}
		</Fold>
	</section>
{/if}

<style>
	.watch {
		position: absolute;
	}

	.similar {
		display: flex;
		flex-direction: column;
		gap: var(--space-2);
	}

	.strip {
		display: flex;
		align-items: stretch;
		gap: var(--space-1);
		min-inline-size: 0;
	}

	.strip :global(.scroll-root) {
		min-inline-size: 0;
		flex: 1 1 auto;
	}

	ul {
		display: flex;
		flex-wrap: nowrap;
		gap: var(--space-2);
		list-style: none;
		margin: 0;
		padding: var(--space-1);
	}

	li {
		flex: none;
	}
</style>
