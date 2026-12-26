<script lang="ts">
	/* What a finished run found past its suggestions, folded: the settings that already match, its
	 * notes, the decoder, previews on the GPU and each installed model. How many readings were
	 * disturbed is one line in view, since such a result may be wrong; which ones is folded, and one
	 * alone is that line. */
	import { Fold, SectionHeading } from '$lib/components/common';
	import type { Recommendation, SelfTest } from '$lib/shell/selftest';
	import Readings, { type Reading } from './Readings.svelte';
	import { COPY } from './Performance.search';

	let { selfTest, same = [] }: { selfTest: SelfTest; same?: Recommendation[] } = $props();

	const M = COPY.measure;

	/* The notes the server marks as warnings, a reading taken while other programs were busy. */
	const warnings = $derived(selfTest.warnings);
	const notes = $derived([
		...(warnings.length > 1 ? warnings : []),
		...selfTest.notes.filter((one) => !warnings.includes(one))
	]);
	const matching = $derived(
		same.map((one) => ({
			name: one.label,
			value: one.current === 0 ? M.automatic : String(one.current)
		}))
	);
	const decode = $derived(selfTest.measurement?.decode ?? null);
	const card = $derived(selfTest.card && !selfTest.card.failed ? selfTest.card : null);
	const models = $derived(selfTest.models.filter((one) => !one.failed));

	function previews(): Reading[] {
		return (card?.levels ?? []).map((level) => ({
			name: M.level(level.at_once),
			value: M.previews(level.per_second),
			best: level.at_once === card?.best_at_once
		}));
	}

	/* The most memory one task took: a run on its own can take more than the model's first file. */
	function oneTask(model: SelfTest['models'][number]): number {
		const alone = model.levels.find((level) => level.at_once === 1);
		return Math.max(model.megabytes ?? 0, alone?.megabytes ?? 0);
	}

	function rate(level: SelfTest['models'][number]['levels'][number]): string {
		if (level.failed > 0) return M.levelFailed(level.failed, level.at_once, level.files_per_second);
		return level.files_per_second > 0 ? M.files(level.files_per_second) : M.unmeasuredShort;
	}

	function files(model: SelfTest['models'][number]): Reading[] {
		return model.levels.map((level) => ({
			name: M.level(level.at_once),
			value: rate(level),
			best: level.at_once === model.best_at_once
		}));
	}
</script>

{#if warnings.length > 0}
	<p class="said" data-testid="self-test-disturbed">{M.disturbed(warnings)}</p>
{/if}
{#if matching.length > 0 || notes.length > 0 || decode || card || models.length > 0}
	<Fold summary={M.found} id="performance.found">
		<div class="found" data-testid="self-test-found">
			{#if matching.length > 0}
				<div data-testid="self-test-matching">
					<SectionHeading level={3}>{M.matches}</SectionHeading>
					<Readings rows={matching} compact />
				</div>
			{/if}
			{#each notes as note (note)}
				<p class="said" data-testid="self-test-note">{note}</p>
			{/each}
			{#if decode}
				<!-- The two rates Generate and Identify read every file by. -->
				<p class="said" data-testid="self-test-decode">
					{M.decode(
						Math.round(decode.frames_per_second),
						Math.round(decode.seek_seconds * 1000),
						selfTest.measurement?.storages.some((one) => one.remote) ?? false
					)}
				</p>
			{/if}
			{#if card}
				<div data-testid="self-test-card">
					<SectionHeading level={3}>{COPY.measure.gpu}</SectionHeading>
					<Readings rows={previews()} compact />
				</div>
			{/if}
			{#if models.length > 0}
				<!-- A model not measured is said in the notes, so only the measured are listed. -->
				<div data-testid="self-test-models">
					<SectionHeading level={3}>{COPY.measure.models}</SectionHeading>
					{#each models as model (model.name)}
						<p class="model">{M.modelOn(model.name, model.device)}</p>
						<Readings rows={files(model)} compact />
						{#if model.seconds_per_file !== null && model.seconds_per_file !== undefined}
							<p class="said">
								{M.perFile(model.seconds_per_file, oneTask(model), model.card_megabytes)}
							</p>
						{/if}
					{/each}
				</div>
			{/if}
		</div>
	</Fold>
{/if}

<style>
	.found {
		display: flex;
		flex-direction: column;
		gap: var(--space-3);
	}

	.said {
		margin: 0;
		max-inline-size: var(--reading-measure);
		color: var(--sift-ink-2);
		font: var(--text-body);
	}

	.found .said {
		font: var(--text-body-sm);
	}

	.model {
		margin: var(--space-3) 0 0;
		color: var(--sift-ink);
		font: var(--text-body-sm);
		font-weight: 600;
	}
</style>
