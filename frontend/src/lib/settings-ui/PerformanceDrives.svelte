<script lang="ts">
	/* Your drives and shares: one row per storage the benchmark read, its top speed, how many
	 * library folders are on it and how many reads Sift uses there; the ladder and the other rates folded under Details. */
	import type { components } from '$lib/api/schema';
	import { Fold, LabelledRow, MoreAbout, SectionHeading } from '$lib/components/common';
	import { counted } from '$lib/entity/entity-counts';
	import { size } from '$lib/library/facts';
	import Readings, { type Reading } from './Readings.svelte';
	import { COPY, SHARES_ANCHOR } from './Performance.search';

	type Storage = components['schemas']['StorageCurveView'];

	/** `shareReads`: files read per share as set, 0 where each share reads at its own number. */
	let { storages, shareReads }: { storages: Storage[]; shareReads: number } = $props();

	const M = COPY.measure;

	/* The server names a storage for a sentence ("drive C:"); a row's name starts a line. */
	function named(label: string): string {
		return label.charAt(0).toUpperCase() + label.slice(1);
	}

	/* The most any level gave, or the quickest level where the server sent no ceiling. */
	function top(one: Storage): number | null {
		if (one.ceiling_mb_per_second) return one.ceiling_mb_per_second;
		const rates = one.levels.map((level) => level.megabytes_per_second);
		return rates.length > 0 ? Math.max(...rates) : null;
	}

	/* A share is read at the number set for every share, else its own. A local drive has a limit
	   only where more reads slow it down; without one it says where it was quickest instead. */
	function width(one: Storage): string | null {
		if (one.remote && shareReads > 0) return M.readsAt(shareReads);
		if (one.reads_at_once) return M.readsAt(one.reads_at_once);
		return one.best_at_once ? M.quickestAt(one.best_at_once) : null;
	}

	/* Whether Sift reads wider here than the line in bold, by the storage's own number. */
	function wider(one: Storage): boolean {
		if (one.remote && shareReads > 0) return false;
		return (one.reads_at_once ?? 0) > (one.best_at_once ?? 0);
	}

	function ladder(one: Storage): Reading[] {
		return one.levels.map((level) => ({
			name: M.reads(level.at_once),
			value: M.rate(level.megabytes_per_second),
			best: level.at_once === one.best_at_once
		}));
	}

	function rates(one: Storage): Reading[] {
		const rows: Reading[] = [];
		if (one.remote && shareReads > 0) rows.push({ name: M.perShare, value: counted(shareReads) });
		if (one.small_files_per_second && one.small_mb_per_second) {
			const value = M.photosRate(one.small_files_per_second, one.small_mb_per_second);
			rows.push({ name: M.photos, value });
		}
		if (one.listed_per_second) rows.push({ name: M.listed, value: counted(one.listed_per_second) });
		if (one.achieved_mb_per_second) {
			const value = M.achievedRate(one.achieved_mb_per_second, one.achieved_percent);
			rows.push({ name: M.achieved, value });
		}
		if (one.read_megabytes) {
			rows.push({ name: M.readSince, value: size(one.read_megabytes * 1_000_000) ?? '' });
		} else if (one.remote) {
			rows.push({ name: M.readSince, value: M.notReadYet });
		}
		return rows;
	}
</script>

<section class="drives" data-testid="self-test-storages">
	<SectionHeading level={3} id={SHARES_ANCHOR}>{COPY.measure.shares}</SectionHeading>
	<p class="lede" data-testid="self-test-seek-speeds">{M.seekSpeeds}</p>
	{#if shareReads > 0}
		<MoreAbout><p data-testid="self-test-share-reads">{M.shareReads(shareReads)}</p></MoreAbout>
	{/if}
	{#each storages as one (one.storage)}
		{@const fast = top(one)}
		{@const reads = width(one)}
		{@const steps = ladder(one)}
		{@const more = rates(one)}
		<div class="storage" data-storage={one.storage}>
			<LabelledRow
				label={named(one.label)}
				help={one.folder_count ? M.folderCount(one.folder_count) : undefined}
				looseColumn
			>
				{#snippet foot()}
					{#if one.failed}
						<p class="said" data-testid="self-test-unmeasured-storage">
							{M.notMeasured(one.failed)}
						</p>
					{/if}
					{#if steps.length > 0 || more.length > 0 || one.folders}
						<Fold summary={M.details}>
							{#if steps.length > 0}<Readings rows={steps} compact testid="storage-ladder" />{/if}
							{#if wider(one)}<p class="said" data-testid="storage-wider">{M.widerReads}</p>{/if}
							{#if more.length > 0}<Readings rows={more} compact testid="storage-rates" />{/if}
							{#if one.folders}
								<p class="said names" data-testid="storage-folders">
									<span class="name">{M.folders}</span>
									{one.folders}
								</p>
							{/if}
						</Fold>
					{/if}
				{/snippet}
				<span class="figures" data-testid="storage-glance">
					{#if one.failed}
						<span>{M.unmeasuredShort}</span>
					{:else}
						{#if fast !== null}<span class="speed">{M.upTo(fast)}</span>{/if}
						{#if reads}<span>{reads}</span>{/if}
					{/if}
				</span>
			</LabelledRow>
		</div>
	{/each}
</section>

<style>
	.drives {
		display: flex;
		flex-direction: column;
	}

	.lede,
	.said {
		margin: 0;
		color: var(--sift-ink-2);
		font: var(--text-body-sm);
	}

	.lede {
		max-inline-size: var(--reading-measure);
	}

	/* Two short lines against the column's end, figures in tabular digits. */
	.figures {
		display: flex;
		flex-direction: column;
		align-items: flex-end;
		gap: var(--space-1);
		color: var(--sift-ink-2);
		font: var(--text-body-sm);
		font-variant-numeric: tabular-nums;
		text-align: end;
	}

	.speed {
		color: var(--sift-ink);
		font: var(--text-body);
		font-weight: 600;
		font-variant-numeric: tabular-nums;
	}

	.storage {
		min-inline-size: 0;
	}

	.names {
		margin-block-start: var(--space-3);
	}

	.names .name {
		color: var(--sift-ink);
		font-weight: 600;
	}

	@media (max-width: 767px), (pointer: coarse) and (max-height: 500px) and (max-width: 1023px) {
		.figures {
			align-items: flex-start;
			text-align: start;
		}
	}
</style>
