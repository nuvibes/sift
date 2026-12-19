<script lang="ts">
	/* Signing on network shares, drawn from a report as one row: what signing proves, what Windows
	 * says now and the one press, the rest under More about this. While it is off, a caution
	 * stands above it; while it is on, what turning it off reaches stays beside the press. */
	import { Button, LabelledRow, Note } from '$lib/components/common';
	import { COPY, type SigningReport } from './smb-signing';

	interface Props {
		report: SigningReport;
		/** The sentence the last press got, from what Windows said after it. */
		said?: string | null;
		busy?: boolean;
		onturn: (on: boolean) => void;
	}

	let { report, said = null, busy = false, onturn }: Props = $props();

	const off = $derived(report.state === 'not_required');
</script>

<div class="signing" data-testid="smb-signing">
	{#if off}
		<div data-testid="smb-signing-off">
			<Note tone="caution">{COPY.stillOff}</Note>
		</div>
	{/if}
	<LabelledRow
		label={COPY.heading}
		help={COPY.help}
		disclosure={`${COPY.what} ${COPY.speed} ${COPY.reconnect} ${COPY.nas}`}
	>
		{#snippet foot()}
			<span class="said" data-testid="smb-signing-state">{COPY.state[report.state]}</span>
			{#if report.state === 'required'}<span class="said">{COPY.whole}</span>{/if}
			{#if said}
				<span class="said" role="status" data-testid="smb-signing-said">{said}</span>
			{/if}
		{/snippet}
		{#if report.state !== 'unknown'}
			<Button
				tone={off ? 'primary' : 'secondary'}
				{busy}
				disabled={busy}
				onclick={() => onturn(off)}
			>
				{off ? (report.offFromSift ? COPY.turnBackOn : COPY.turnOn) : COPY.turnOff}
			</Button>
		{/if}
	</LabelledRow>
</div>

<style>
	.signing {
		display: flex;
		flex-direction: column;
		gap: var(--space-2);
		margin-block-start: var(--space-4);
	}

	.said {
		display: block;
	}
</style>
