<script lang="ts">
	/* Settings > Faces: subscribing to a facial fingerprints file somebody publishes at an https
	 * address, and each subscription with its Pause, Check now and Remove. The address is typed
	 * once and never shown again: a row names its host. */
	import {
		Button,
		ConfirmDialog,
		FirstFew,
		Hint,
		Problem,
		SettingLink,
		ShowMore,
		Switch,
		TextInput
	} from '$lib/components/common';
	import LabelledRow from '$lib/components/common/LabelledRow.svelte';
	import { settingChanges, whenChanged } from '$lib/library/changes.svelte';
	import { ApiError } from '$lib/api/client';
	import { toasts } from '$lib/shell/toasts.svelte';
	import { onRecord } from '$lib/shell/when';
	import { decided } from '$lib/organize/organize.svelte';
	import {
		checkSubscription,
		pauseSubscription,
		subscribe,
		subscriptions,
		unsubscribe,
		type FingerprintSubscription
	} from '$lib/people/fingerprint-subscriptions';
	import { FACES_ENABLED_KEY as ENABLED_KEY } from '$lib/people/faces.svelte';
	import { COPY } from './Faces.search';

	interface Props {
		/** Whether recognition is on: off, nothing is asked and the rows say so. */
		enabled: boolean;
		/** The switch's own name, for the sentence that links to it. */
		switchLabel: string;
		/** A subscription went with what it brought, so the pane's other lists changed. */
		onchanged: () => void;
	}

	let { enabled, switchLabel, onchanged }: Props = $props();

	const WORDS = COPY.subscriptions;

	let rows = $state<FingerprintSubscription[]>([]);
	let failed = $state(false);
	const steps = new FirstFew(() => rows.length);
	let name = $state('');
	let address = $state('');
	let adding = $state(false);
	let problem = $state('');
	let busy = $state<string | null>(null);
	let removing = $state<FingerprintSubscription | null>(null);
	let removeOpen = $state(false);
	let alsoRemove = $state(false);

	async function read() {
		try {
			rows = await subscriptions();
			failed = false;
		} catch {
			failed = true;
		}
	}

	$effect(() => {
		void read();
	});
	/* A check ends long after its press, and another admin may add or remove one. */
	whenChanged(settingChanges, () => void read());

	async function add(event: SubmitEvent) {
		event.preventDefault();
		problem = '';
		if (name.trim() === '' || address.trim() === '') {
			problem = WORDS.needsBoth;
			return;
		}
		adding = true;
		try {
			await subscribe(name.trim(), address.trim());
			name = '';
			address = '';
			await read();
		} catch (error) {
			problem = error instanceof ApiError && error.detail ? error.detail : WORDS.couldNot;
		} finally {
			adding = false;
		}
	}

	async function act(row: FingerprintSubscription, work: () => Promise<unknown>) {
		if (busy !== null) return;
		busy = row.id;
		try {
			await work();
			await read();
		} catch {
			toasts.show(WORDS.couldNot, { tone: 'error' });
		} finally {
			busy = null;
		}
	}

	async function remove(row: FingerprintSubscription, keep: boolean) {
		await act(row, async () => {
			const removed = await unsubscribe(row.id, keep);
			decided(WORDS.removed(row.name), removed.decision_id ?? null, { after: onchanged });
			if (!keep) onchanged();
		});
	}

	function line(row: FingerprintSubscription): string {
		if (row.paused) return WORDS.paused;
		const when = row.checked_at ? onRecord(row.checked_at / 1000, { inline: true }) : '';
		return row.outcome === 'refused' ? '' : WORDS.said(row.outcome ?? null, row.fresh, when);
	}
</script>

<LabelledRow id="faces.subscribe" label={WORDS.subscribe} help={WORDS.subscribeHelp} wide>
	<!-- `novalidate`: a mistyped address is answered in the form's own words, not the browser's. -->
	<form class="subscribe" novalidate onsubmit={(event) => void add(event)}>
		<label class="field-label" for="faces-subscribe-name">{WORDS.name}</label>
		<TextInput id="faces-subscribe-name" bind:value={name} maxlength={120} />
		<label class="field-label" for="faces-subscribe-address">{WORDS.address}</label>
		<TextInput
			id="faces-subscribe-address"
			type="url"
			placeholder="https://"
			bind:value={address}
			maxlength={2048}
		/>
		<p class="small">{WORDS.subscribeMore}</p>
		<div class="press">
			<Button type="submit" icon="add" busy={adding}>
				{adding ? WORDS.busy : WORDS.action}
			</Button>
		</div>
		<Problem message={problem} />
	</form>
</LabelledRow>

{#if failed}
	<p class="small">{WORDS.couldNotRead}</p>
{:else if rows.length > 0}
	<div class="subscriptions">
		<p class="label">{WORDS.label}</p>
		{#if !enabled}
			<p class="small">
				{WORDS.off[0]}<SettingLink section="faces" setting={ENABLED_KEY}>
					{switchLabel}
				</SettingLink>{WORDS.off[1]}
			</p>
		{/if}
		<ul class="rows">
			{#each steps.of(rows) as row (row.id)}
				<li>
					<span class="row">
						<span class="name">{row.name}</span>
						<span class="line">{WORDS.holds(row.host, row.people)}</span>
						{#if line(row)}
							<span class="line">{line(row)}</span>
						{/if}
						{#if row.outcome === 'refused' && !row.paused && row.said}
							<span class="line failing">{row.said} {WORDS.kept(row.people)}</span>
						{/if}
					</span>
					<span class="presses">
						<Button
							tone="ghost"
							onclick={() => void act(row, () => pauseSubscription(row.id, !row.paused))}
						>
							{row.paused ? WORDS.resume : WORDS.pause}
						</Button>
						<Hint
							heading={WORDS.checkNow}
							sentence={enabled ? undefined : WORDS.checkNeedsSwitch(switchLabel)}
						>
							<Button
								tone="ghost"
								disabled={!enabled}
								onclick={() =>
									void act(row, async () => {
										await checkSubscription(row.id);
										toasts.show(WORDS.checking(row.name));
									})}
							>
								{WORDS.checkNow}
							</Button>
						</Hint>
						<Button
							tone="ghost"
							busy={busy === row.id}
							onclick={() => {
								removing = row;
								alsoRemove = false;
								removeOpen = true;
							}}
						>
							{WORDS.remove}
						</Button>
					</span>
				</li>
			{/each}
		</ul>
		<ShowMore of={steps} noun={WORDS.noun} />
	</div>
{/if}

<ConfirmDialog
	bind:open={removeOpen}
	destructive
	title={WORDS.removeTitle(removing?.name ?? '')}
	consequence={WORDS.removeConsequence(alsoRemove)}
	confirmLabel={alsoRemove ? WORDS.removeBoth : WORDS.remove}
	onconfirm={() => {
		if (removing) void remove(removing, !alsoRemove);
	}}
>
	{#snippet extra()}
		<div class="also">
			<Switch
				id="faces-subscription-also"
				checked={alsoRemove}
				onCheckedChange={(on: boolean) => (alsoRemove = on)}
			/>
			<label for="faces-subscription-also">
				{WORDS.alsoRemove(removing?.faces ?? 0, removing?.waiting ?? 0)}
			</label>
		</div>
	{/snippet}
</ConfirmDialog>

<style>
	.subscribe {
		display: flex;
		flex-direction: column;
		gap: var(--space-2);
	}

	.press {
		display: flex;
		justify-content: var(--row-pack, flex-end);
	}

	.field-label {
		font: var(--text-body-sm);
		color: var(--sift-ink-2);
	}

	.subscriptions {
		display: flex;
		flex-direction: column;
		gap: var(--space-2);
	}

	.label {
		margin: 0;
		color: var(--sift-ink);
	}

	.small {
		margin: 0;
		font: var(--text-body-sm);
		color: var(--sift-ink-3);
	}

	/* The name and its lines on the left, the three presses on the right. */
	.rows {
		margin: 0;
		padding: var(--space-1) var(--space-3) var(--space-1) var(--space-2);
		list-style: none;
		display: flex;
		flex-direction: column;
		gap: var(--space-2);
	}

	.rows li {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		gap: var(--space-2) var(--space-3);
	}

	.row {
		display: flex;
		flex-direction: column;
		flex: 1 1 14rem;
		min-inline-size: 0;
	}

	.presses {
		display: flex;
		flex-wrap: wrap;
		gap: var(--space-1);
	}

	.name {
		color: var(--sift-ink);
	}

	.line {
		font: var(--text-body-sm);
		color: var(--sift-ink-3);
	}

	.failing {
		color: var(--sift-bad-text);
	}

	.also {
		display: flex;
		align-items: center;
		gap: var(--space-2);
	}
</style>
