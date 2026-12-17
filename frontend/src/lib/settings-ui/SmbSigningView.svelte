<script lang="ts">
	/* Signing on network shares, drawn from a report: what signing does, what turning it off
	 * means, what Windows says now, and the one press. While it is off, a caution stands above it. */
	import { Button, Note, SectionHeading } from '$lib/components/common';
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
	<SectionHeading level={3}>{COPY.heading}</SectionHeading>
	{#if off}
		<div data-testid="smb-signing-off">
			<Note tone="caution">{COPY.stillOff}</Note>
		</div>
	{/if}
	<p class="verdict">{COPY.what}</p>
	<p class="verdict">{COPY.whole} {COPY.speed}</p>
	<p class="verdict">{COPY.reconnect} {COPY.nas}</p>
	<div class="act">
		<p class="verdict" data-testid="smb-signing-state">{COPY.state[report.state]}</p>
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
	</div>
	{#if said}
		<p class="verdict" role="status" data-testid="smb-signing-said">{said}</p>
	{/if}
</div>

<style>
	.signing {
		display: flex;
		flex-direction: column;
		gap: var(--space-2);
		margin-block-start: var(--space-4);
		max-inline-size: var(--reading-measure);
	}

	.verdict {
		margin: 0;
		color: var(--sift-ink-2);
		font: var(--text-body);
	}

	.act {
		display: flex;
		align-items: center;
		justify-content: space-between;
		gap: var(--space-3);
		flex-wrap: wrap;
	}
</style>
