<script lang="ts">
	/* NOT ON THE GALLERY: it asks the server to weigh real picks. */
	import { kindsWords, LEARNS_SENTENCE, learnsCounts, joined, throughWords } from './manifest';
	import SwapManifest from './SwapManifest.svelte';
	import HistorySentence from '$lib/components/common/HistorySentence.svelte';
	import { pieceOf } from '$lib/components/common/toast-pieces';
	import { leftOutPieces, namedFile } from './left-out';
	import ShowWhich from './ShowWhich.svelte';
	import {
		leftOutFiles,
		leftOutWords,
		sendingWords,
		tooLongWords,
		weighPicks,
		type Chosen
	} from './swap';
	import type { KeptOutFile, Weight } from './wire';

	interface Props {
		chosen: Chosen[];
		both?: boolean;
		weight?: Weight | null;
		tunnel?: { name: string; rate_bps?: number | null } | null;
	}

	let { chosen, both = false, weight = $bindable(null), tunnel = null }: Props = $props();

	const WEIGH_AFTER_MS = 300;

	let asked = 0;

	$effect(() => {
		const picks = chosen;
		const mine = ++asked;
		if (picks.length === 0) {
			weight = null;
			return;
		}
		const timer = setTimeout(() => {
			weighPicks(picks).then(
				(answer) => {
					if (mine === asked) weight = answer;
				},
				() => {
					if (mine === asked) weight = null;
				}
			);
		}, WEIGH_AFTER_MS);
		return () => clearTimeout(timer);
	});

	const shown = $derived(weight && chosen.length > 0 ? weight : null);
	const groups = $derived(shown?.groups && shown.groups.length > 0 ? shown.groups : null);
	const sending = $derived(shown ? sendingWords(shown, chosen, both) : '');
	const kinds = $derived(
		groups && shown
			? joined(
					kindsWords(groups),
					throughWords(shown.bytes, tunnel?.rate_bps, tunnel?.name ?? null)
				)
			: ''
	);
	const leftOut = $derived(
		shown
			? leftOutWords(groups ? [] : shown.left_out, shown.left_out_other, shown.left_out_file)
			: []
	);
	const runs = (words: (typeof leftOut)[number]) =>
		(typeof words === 'string' ? [words] : words).map(pieceOf);
	const counts = $derived(groups ? learnsCounts(shown?.learns) : null);
</script>

{#if sending}
	<p class="weight">{sending}</p>
{/if}
{#each tooLongWords(shown?.too_long) as line, at (at)}
	<p class="left-out">{line}</p>
{/each}
{#if groups}
	{#if kinds}<p class="left-out">{kinds}</p>{/if}
	<SwapManifest {groups} label="What you are offering" weighing />
{/if}
{#key shown}
	{#each leftOut as line, at (at)}
		<p class="left-out"><HistorySentence pieces={runs(line)} /></p>
	{/each}
	{#if shown && shown.left_out_other > 1}
		<ShowWhich total={shown.left_out_other} read={(offset) => leftOutFiles(chosen, offset)}>
			{#snippet row(file: KeptOutFile)}
				<HistorySentence pieces={runs([...leftOutPieces(namedFile(file), file), '.'])} />
			{/snippet}
		</ShowWhich>
	{/if}
{/key}
{#if groups}
	<p class="weight">{LEARNS_SENTENCE}</p>
	{#if counts}<p class="left-out">{counts}</p>{/if}
{/if}

<style>
	.weight,
	.left-out {
		margin: 0;
		font: var(--text-body-sm);
		color: var(--sift-ink-2);
		font-variant-numeric: tabular-nums;
	}

	.left-out {
		color: var(--sift-ink-3);
	}
</style>
