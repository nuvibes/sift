<script lang="ts">
	/* WHY NOT BITS-UI: there is nothing here to reach for. */
	import Icon from '$lib/components/Icon.svelte';
	import Hint from '$lib/components/common/Hint.svelte';
	import {
		afterWords,
		boxIcon,
		boxRowLabel,
		madeIcon,
		madeLabel
	} from '$lib/components/shell/facet-labels';
	import type { components } from '$lib/api/schema';

	type Source = components['schemas']['EnrichedBy'] & { act?: string | null };

	type Said = 'enriched' | 'created';

	interface Props {
		sources: readonly Source[];
		said?: Said;
		padded?: boolean;
		onPage?: boolean;
	}

	let { sources, said = 'enriched', padded = false, onPage = false }: Props = $props();

	function row(one: Source): string {
		return one.name === null || one.name === undefined
			? madeLabel(one.via, one.act)
			: boxRowLabel(one.name);
	}

	const SAID: Record<Said, string> = {
		enriched: 'Enriched by',
		created: 'Created by'
	};

	const MEANS: Record<Said, string> = {
		enriched: 'Sift added these details from this source.',
		created: 'Sift created this from this source.'
	};

	function words(one: Source): string {
		return `${SAID[said]} ${afterWords(row(one))}`;
	}
</script>

{#if sources.length > 0}
	<span class="marks" class:padded class:page={onPage} role="group" aria-label={SAID[said]}>
		{#each sources as one, at (`${at}:${one.via}:${one.name ?? ''}`)}
			{@const glyph = boxIcon(one.box) ?? madeIcon(one.via, one.act)}
			{#if glyph}
				<Hint heading={words(one)} sentence={MEANS[said]} placement="bottom">
					<span class="mark" role="img" aria-label={words(one)}>
						<Icon name={glyph} size={padded ? 20 : 18} />
					</span>
				</Hint>
			{/if}
		{/each}
	</span>
{/if}

<style>
	.marks {
		display: inline-flex;
		align-items: center;
		gap: var(--space-1);
	}

	.mark {
		display: inline-flex;
		align-items: center;
		color: var(--sift-accent-text);
	}

	.page .mark {
		color: var(--sift-accent);
	}

	.padded .mark {
		padding: var(--space-1) var(--space-2);
	}
</style>
