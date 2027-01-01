<script lang="ts" module>
	export const TILE_SIZE_NOTE =
		"The smallest tiles don't show the icons at the top, so they stay easy to read.";
</script>

<script lang="ts">
	import Icon from '$lib/components/Icon.svelte';
	import MoreAbout from '$lib/components/common/MoreAbout.svelte';
	import { HIDDEN_WORDS, markFor, type Mark } from '$lib/library/sharing-marks';

	const ON_A_FILE = { file: true };

	const CASES: { mark: Mark; note: string }[] = [
		{
			mark: markFor({ shared: true, shared_here: true }, ON_A_FILE)!,
			note: "Solid: shared on this file only. To change it, open the file's sharing."
		},
		{
			mark: markFor({ restricted: true, restricted_here: true }, ON_A_FILE)!,
			note: 'Solid: restricted on this file only. This overrides sharing on any folder, Tag or Collection the file is in.'
		},
		{
			mark: markFor({ shared: true, restricted: true, shared_here: true }, ON_A_FILE)!,
			note: "Shared with one guest and restricted for another. Open the file's sharing to see who."
		},
		{
			mark: markFor({ shared: true }, ON_A_FILE)!,
			note: 'Outlined: shared through something the file is in, such as a folder, Tag or Collection. Change the sharing there.'
		},
		{
			mark: markFor({ restricted: true }, ON_A_FILE)!,
			note: 'Outlined: restricted through something the file is in, not on the file itself.'
		}
	];
</script>

<p class="note foot">Only you can see these icons. Guests can't see who anything is shared with.</p>

<MoreAbout>
	<p class="note tile-size">{TILE_SIZE_NOTE}</p>
	<ul class="legend">
		{#each CASES as row (row.mark.words + String(row.mark.filled))}
			<li>
				<span
					class="on-a-tile tile-badge tile-badge-square"
					class:restricted={row.mark.kind === 'restricted'}
					class:both={row.mark.kind === 'both'}
				>
					<Icon name={row.mark.icon} size={16} filled={row.mark.filled} />
				</span>
				<span class="words">
					<span class="what">
						<span class="verb" data-kind={row.mark.kind}>{row.mark.verb}:</span>
						{row.mark.rest}
					</span>
					<span class="note">{row.note}</span>
				</span>
			</li>
		{/each}

		<li>
			<span class="on-a-tile tile-badge tile-badge-square">
				<Icon name="visibility_off" size={16} filled />
			</span>
			<span class="words">
				<span class="what">{HIDDEN_WORDS}</span>
				<span class="note">
					Only shows on hidden files, on the Hidden page or after you unlock Hidden.
				</span>
			</span>
		</li>
	</ul>
</MoreAbout>

<style>
	.legend {
		display: flex;
		flex-direction: column;
		gap: var(--space-3);
		margin: var(--space-3) 0 0;
		padding: 0;
		list-style: none;
	}

	li {
		display: flex;
		align-items: flex-start;
		gap: var(--space-3);
	}

	.on-a-tile {
		color: var(--sift-ok);
	}

	.on-a-tile.restricted {
		color: var(--sift-bad-text);
	}

	.on-a-tile.both {
		color: var(--sift-warn);
	}

	.words {
		display: flex;
		flex-direction: column;
		gap: var(--space-half);
		min-inline-size: 0;
		max-inline-size: var(--reading-measure);
	}

	.what {
		font: var(--text-body);
		color: var(--sift-ink);
	}

	.verb[data-kind='shared'] {
		color: var(--sift-ok);
	}

	.verb[data-kind='restricted'] {
		color: var(--sift-bad-text);
	}

	.verb[data-kind='both'] {
		color: var(--sift-warn);
	}

	.note {
		font: var(--text-body-sm);
		color: var(--sift-ink-3);
	}

	.foot {
		margin: var(--space-4) 0 var(--space-2);
	}

	.tile-size {
		margin: var(--space-3) 0 0;
	}
</style>
