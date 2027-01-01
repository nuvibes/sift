<script lang="ts">
	import { onMount } from 'svelte';
	import Badge from '$lib/components/common/Badge.svelte';
	import Button from '$lib/components/common/Button.svelte';
	import ChooseFile from '$lib/components/common/ChooseFile.svelte';
	import ConfirmDialog from '$lib/components/common/ConfirmDialog.svelte';
	import DataRow from '$lib/components/common/DataRow.svelte';
	import DataRows from '$lib/components/common/DataRows.svelte';
	import Fold from '$lib/components/common/Fold.svelte';
	import FormCard from '$lib/components/common/FormCard.svelte';
	import MoreAbout from '$lib/components/common/MoreAbout.svelte';
	import Note from '$lib/components/common/Note.svelte';
	import Problem from '$lib/components/common/Problem.svelte';
	import SectionHeading from '$lib/components/common/SectionHeading.svelte';
	import Select from '$lib/components/common/Select.svelte';
	import Switch from '$lib/components/common/Switch.svelte';
	import TextArea from '$lib/components/common/TextArea.svelte';
	import TextInput from '$lib/components/common/TextInput.svelte';
	import Tooltip from '$lib/components/common/Tooltip.svelte';
	import Hint from '$lib/components/common/Hint.svelte';
	import Icon from '$lib/components/Icon.svelte';
	import { toasts } from '$lib/shell/toasts.svelte';
	import { session } from '$lib/shell/session.svelte';
	import ExitAddress from './ExitAddress.svelte';
	import FieldRow from './FieldRow.svelte';
	import { Tunnels, addressOf, addressPhrase, type Tunnel } from './tunnels-state.svelte';
	import { COPY as PANE } from './Sites.search';
	import { GREYED, momentary } from '$lib/tips/greyed';

	const COPY = PANE.tunnels;

	let { tunnels = new Tunnels() }: { tunnels?: Tunnels } = $props();
	// svelte-ignore state_referenced_locally
	tunnels.follow();

	let deleting = $state<Tunnel | null>(null);
	let deleteOpen = $state(false);
	let name = $state('');
	let config = $state('');
	let importing = $state(false);
	let dragging = $state(false);

	onMount(() => {
		void tunnels.load();
		return tunnels.watch();
	});

	function label(tunnel: Tunnel): string {
		if (session.secretsLocked) return COPY.states.locked;
		if (tunnel.draining) return COPY.states.finishing;
		if (tunnel.up) return COPY.states.connected;
		if (tunnel.enabled) return COPY.states.notConnecting;
		return COPY.states.off;
	}

	function mark(tunnel: Tunnel): 'lock' | undefined {
		return session.secretsLocked ? 'lock' : undefined;
	}

	function hosting(tunnel: Tunnel): string {
		if (tunnel.can_host === true) return COPY.hosting.can;
		if (tunnel.can_host === false) return COPY.hosting.cannot;
		return COPY.hosting.untried;
	}

	function saysMore(tunnel: Tunnel): boolean {
		return label(tunnel) !== COPY.states.off;
	}

	function badge(tunnel: Tunnel): 'done' | 'blocked' | 'queued' {
		if (session.secretsLocked) return 'queued';
		if (tunnel.up) return 'done';
		if (tunnel.enabled) return 'blocked';
		return 'queued';
	}

	function asking(tunnel: Tunnel): boolean {
		return tunnels.checks[tunnel.id] === null;
	}

	async function report(work: Promise<string | undefined>): Promise<void> {
		const refusal = await work;
		if (refusal) toasts.show(refusal, { tone: 'error' });
	}

	async function add(event: SubmitEvent): Promise<void> {
		event.preventDefault();
		importing = true;
		const refusal = await tunnels.add(name.trim(), config);
		importing = false;
		tunnels.importError = refusal;
		if (!refusal) {
			name = '';
			config = '';
			toasts.show(COPY.imported, { tone: 'success' });
		}
	}

	async function toggle(tunnel: Tunnel, on: boolean): Promise<void> {
		await report(on ? tunnels.start(tunnel) : tunnels.stop(tunnel));
	}

	async function replace(tunnel: Tunnel, files: FileList | null): Promise<void> {
		const file = files?.[0];
		if (!file) return;
		const text = await file.text();
		if (!text.trim()) {
			toasts.show(COPY.emptyFile, { tone: 'error' });
			return;
		}
		const refusal = await tunnels.replaceConfig(tunnel, text);
		toasts.show(refusal ?? COPY.replaced(tunnel.name), { tone: refusal ? 'error' : 'success' });
	}

	const sendable = $derived(name.trim() !== '' && config.trim() !== '');

	async function chosen(file: File | null | undefined): Promise<void> {
		if (!file) return;
		config = await file.text();
		if (!name.trim()) name = file.name.replace(/\.conf$/i, '');
	}

	async function dropped(event: DragEvent): Promise<void> {
		event.preventDefault();
		dragging = false;
		await chosen(event.dataTransfer?.files?.[0]);
	}
</script>

<section>
	<SectionHeading id="sites.tunnels">{COPY.name}</SectionHeading>
	<p class="lede">{COPY.lede}</p>
	<MoreAbout>
		<p>{COPY.noFallback}</p>
	</MoreAbout>

	<Problem message={tunnels.problem} />

	{#if tunnels.items.length > 0}
		<div class="list">
			<DataRows items={tunnels.items} key={(item: Tunnel) => item.id} label={COPY.name} edges>
				{#snippet row(item: Tunnel)}
					<DataRow>
						<span class="name">{item.name}</span>
						{#if item.problem && !item.up}
							<span class="detail">{item.problem}</span>
						{/if}
						<span class="detail hosting">{hosting(item)}</span>
						{#if item.up && item.id in tunnels.checks}
							{@const found = tunnels.checks[item.id]}
							<span class="detail" role="status">
								{#if !found}
									{COPY.check.asking}
								{:else if 'refusal' in found}
									{found.refusal}
								{:else if !found.connected}
									{COPY.check.off}
								{:else if found.address}
									{COPY.check.seen(item.name)}
									<ExitAddress address={found.address} what={COPY.check.seenPhrase(item.name)} />
								{:else}
									{COPY.check.noAnswer}
								{/if}
							</span>
						{/if}
						{#snippet trailing()}
							{@const address = addressOf(item)}
							{#if address}
								<span class="server">
									Tunnel server
									<ExitAddress {address} what={addressPhrase(item.name)} />
								</span>
							{/if}
							{#if saysMore(item)}
								<Badge state={badge(item)} label={label(item)} icon={mark(item)} />
							{/if}
							<Hint
								onlyWhy
								heading={item.name}
								sentence={session.secretsLocked ? GREYED.secretsLocked : ''}
							>
								<Switch
									checked={item.enabled && !session.secretsLocked}
									disabled={tunnels.busy || session.secretsLocked}
									label={COPY.use(item.name)}
									onCheckedChange={(on: boolean) => void toggle(item, on)}
								/>
							</Hint>
						{/snippet}
						{#snippet actions()}
							<Hint onlyWhy heading={COPY.check.press} sentence={item.up ? '' : COPY.check.off}>
								<Button
									tone="ghost"
									disabled={!item.up || asking(item)}
									onclick={() => void tunnels.check(item)}
									aria-label={COPY.check.pressFor(item.name)}
								>
									{COPY.check.press}
								</Button>
							</Hint>
							<ChooseFile
								tone="ghost"
								icon="upload"
								accept=".conf,text/plain"
								disabled={momentary(tunnels.busy)}
								label={COPY.replaceFor(item.name)}
								onchoose={(file: File) => void replace(item, [file] as unknown as FileList)}
							>
								{COPY.replace}
							</ChooseFile>
							<Tooltip label="Delete">
								<Button
									tone="ghost"
									icon="delete"
									disabled={momentary(tunnels.busy)}
									onclick={() => {
										deleting = item;
										deleteOpen = true;
									}}
									aria-label={COPY.deleteNamed(item.name)}
								/>
							</Tooltip>
						{/snippet}
					</DataRow>
				{/snippet}
			</DataRows>
		</div>
	{/if}
	<Note>{COPY.hostingHelp}</Note>

	{#if tunnels.items.length > 0}
		<Fold summary={COPY.import}>{@render importForm()}</Fold>
	{:else}
		{@render importForm()}
	{/if}
</section>

{#snippet importForm()}
	<FormCard
		title={COPY.import}
		data-drop-zone
		active={dragging}
		onsubmit={add}
		ondragover={(event: DragEvent) => {
			event.preventDefault();
			dragging = true;
		}}
		ondragleave={() => (dragging = false)}
		ondrop={dropped}
	>
		<div class="drop">
			<Icon name="upload" size={20} />
			<p class="headline">{COPY.drop}</p>
			<ChooseFile accept=".conf,text/plain" label={COPY.chooseLabel} onchoose={chosen}>
				{COPY.choose}
			</ChooseFile>
			<p class="hint">
				{COPY.fileFrom} <code>.conf</code>
				{COPY.fileRest}
			</p>
		</div>

		<FieldRow label={COPY.nameLabel} help={COPY.nameHelp}>
			{#snippet control({ id, describedBy }: { id: string; describedBy: string | undefined })}
				<TextInput {id} bind:value={name} {describedBy} />
			{/snippet}
		</FieldRow>

		<FieldRow label={COPY.configLabel} help={COPY.configHelp} error={tunnels.importError} stacked>
			{#snippet control({
				id,
				describedBy,
				invalid
			}: {
				id: string;
				describedBy: string | undefined;
				invalid: boolean;
			})}
				<div class="paste">
					<TextArea
						{id}
						{invalid}
						bind:value={config}
						{describedBy}
						autocomplete="off"
						spellcheck="false"
						rows={4}
					/>
				</div>
			{/snippet}
			{#snippet press()}
				<Hint
					onlyWhy
					heading={COPY.importButton}
					sentence={session.secretsLocked
						? GREYED.secretsLocked
						: sendable
							? ''
							: GREYED.emptyBoxes}
				>
					<Button
						type="submit"
						icon="upload"
						disabled={!sendable || importing || tunnels.busy || session.secretsLocked}
					>
						{COPY.importButton}
					</Button>
				</Hint>
			{/snippet}
			{#snippet under()}
				{#if session.secretsLocked}
					<p class="blocked" role="status">{COPY.lockedFirst}</p>
				{/if}
			{/snippet}
		</FieldRow>
	</FormCard>
{/snippet}

<ConfirmDialog
	bind:open={deleteOpen}
	title={COPY.deleteTitle(deleting ? deleting.name : null)}
	consequence={COPY.deleteSays}
	confirmLabel={COPY.deleteConfirm}
	onconfirm={() => {
		if (deleting) void report(tunnels.remove(deleting));
		deleting = null;
	}}
/>

<style>
	.server {
		display: inline-flex;
		align-items: center;
		gap: var(--space-1);
		color: var(--sift-ink-3);
		font: var(--text-body-sm);
		white-space: nowrap;
	}

	.blocked {
		margin: 0;
		padding: var(--space-3);
		border-radius: var(--radius-md);
		background: var(--sift-surface-3);
		color: var(--sift-ink-2);
		font: var(--text-body-sm);
	}

	.drop {
		display: flex;
		flex-direction: column;
		align-items: center;
		gap: var(--space-2);
		padding: var(--space-6) var(--space-4);
		border: 1px dashed var(--sift-line);
		border-radius: var(--radius-lg);
		background: var(--sift-surface-2);
		color: var(--sift-ink-3);
		text-align: center;
	}

	:global(.card.active) .drop {
		border-color: var(--sift-accent);
		background: var(--sift-surface-3);
		color: var(--sift-ink);
	}

	.headline {
		margin: 0;
		font: var(--text-body);
		color: var(--sift-ink);
	}

	.hint {
		margin: 0;
		font: var(--text-body-sm);
	}

	.lede {
		margin: 0 0 var(--space-3);
	}

	.list {
		margin-block: var(--space-3) var(--space-2);
	}

	.name {
		font: var(--text-body);
		font-weight: 600;
		color: var(--sift-ink);
	}

	.detail {
		display: block;
		font: var(--text-body-sm);
		color: var(--sift-ink-2);
		white-space: normal;
	}

	.hosting {
		color: var(--sift-ink-3);
	}

	.paste :global(.text-area) {
		font: var(--text-data);
	}
</style>
