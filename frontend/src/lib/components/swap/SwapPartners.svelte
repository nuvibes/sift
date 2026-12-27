<script lang="ts">
	/* NOT ON THE GALLERY: it reads and renames this install's real swap devices. */
	/*
	 * The Swaps page's devices you've swapped with: each device a swap met once both
	 * people said the code matches, by the name given it here, with how often and when. A name is
	 * this admin's own text and nothing the other device said. Rename and Forget wait behind the
	 * three dots, as the device id's reset does; forgetting leaves History as it was.
	 */
	import { faultOr } from '$lib/api/fault';
	import { onMount } from 'svelte';
	import { goto } from '$app/navigation';
	import { ApiError } from '$lib/api/client';
	import {
		Button,
		ConfirmDialog,
		ContextMenuItem,
		Empty,
		FormCard,
		LabelledRow,
		MenuButton,
		MoreAbout,
		Problem,
		ShowMore,
		TextInput
	} from '$lib/components/common';
	import { FirstFew } from '$lib/components/common/show-more.svelte';
	import { deviceWords } from './manifest';
	import { forgetPartner, namePartner, partnerWords, swapPartners, type SwapPartner } from './swap';
	import { SWAPS_HREF, SWAPS_SECTION } from '$lib/swap/swaps-page';
	import { settingChanges, whenChanged } from '$lib/library/changes.svelte';
	import { toasts } from '$lib/shell/toasts.svelte';
	import { sayWhen } from '$lib/shell/when';
	import FieldRow from '$lib/settings-ui/FieldRow.svelte';
	import SettingGroup from '$lib/settings-ui/SettingGroup.svelte';
	import { COPY as PANE } from '$lib/settings-ui/Swaps.search';
	import { momentary } from '$lib/tips/greyed';

	const COPY = PANE.partners;

	let partners = $state<SwapPartner[] | null>(null);
	let problem = $state<string | null>(null);
	let renaming = $state<SwapPartner | null>(null);
	let newName = $state('');
	let forgetting = $state<SwapPartner | null>(null);
	let confirming = $state(false);
	/* Kept past the press, so the title holds its name while the dialog closes. */
	let forgetName = $state('');
	/* Read with the list: when each was last met, said against it. */
	let now = $state(Math.floor(Date.now() / 1000));
	let busy = $state(false);

	async function load(): Promise<void> {
		try {
			partners = await swapPartners();
			now = Math.floor(Date.now() / 1000);
			problem = null;
		} catch (error) {
			problem = faultOr(error, COPY.cannotLoad);
		}
	}

	onMount(() => void load());
	whenChanged(settingChanges, () => void load());

	function startRenaming(partner: SwapPartner): void {
		renaming = partner;
		newName = partner.name ?? '';
	}

	async function act(work: () => Promise<unknown>, done: string): Promise<void> {
		busy = true;
		try {
			await work();
			toasts.show(done);
			problem = null;
			await load();
		} catch (error) {
			problem = error instanceof ApiError ? (error.detail ?? error.message) : COPY.cannotSave;
		} finally {
			busy = false;
		}
	}

	async function rename(): Promise<void> {
		const partner = renaming;
		if (!partner) return;
		renaming = null;
		await act(() => namePartner(partner.device, newName.trim() || null), COPY.renamed);
	}

	async function forget(): Promise<void> {
		const partner = forgetting;
		if (!partner) return;
		forgetting = null;
		await act(() => forgetPartner(partner.device), COPY.forgotten);
	}

	const called = (partner: SwapPartner) =>
		deviceWords(partner.name, partner.device) ?? partner.device;
	const said = (at: number) => sayWhen(at, now);
	/* The last met first, a few, then more by a press. */
	const listed = new FirstFew(() => partners?.length ?? 0);
</script>

<SettingGroup id={SWAPS_SECTION.devices} heading={COPY.heading} help={COPY.help}>
	{#if partners && partners.length === 0}
		<Empty scope="block">{COPY.none}</Empty>
	{/if}
	{#each listed.of(partners ?? []) as partner (partner.device)}
		<LabelledRow label={called(partner)} help={partnerWords(partner, said)}>
			<Button
				onclick={() => void goto(`${SWAPS_HREF}?${new URLSearchParams({ again: partner.device })}`)}
			>
				{COPY.again}
			</Button>
			<MenuButton label={COPY.more(called(partner))} disabled={momentary(busy)}>
				<ContextMenuItem label={COPY.rename} onselect={() => startRenaming(partner)} />
				<ContextMenuItem
					label={COPY.forget.press}
					onselect={() => {
						forgetting = partner;
						forgetName = called(partner);
						confirming = true;
					}}
				/>
			</MenuButton>
		</LabelledRow>
		{#if renaming?.device === partner.device}
			<FormCard onsubmit={rename}>
				<FieldRow label={COPY.name}>
					{#snippet control({ id, describedBy, invalid })}
						<TextInput
							{id}
							{describedBy}
							{invalid}
							type="text"
							autocomplete="off"
							maxlength={60}
							bind:value={newName}
						/>
					{/snippet}
					{#snippet press()}
						<Button tone="ghost" onclick={() => (renaming = null)}>{COPY.cancel}</Button>
						<Button type="submit" tone="primary" icon="save">{COPY.save}</Button>
					{/snippet}
				</FieldRow>
			</FormCard>
		{/if}
	{/each}
	<ShowMore of={listed} noun={COPY.noun} />
	<MoreAbout about={COPY.helpAbout} text={COPY.helpMore} />

	<Problem message={problem} />
</SettingGroup>

<ConfirmDialog
	bind:open={confirming}
	title={COPY.forget.title(forgetName)}
	consequence={COPY.forget.consequence}
	confirmLabel={COPY.forget.press}
	onconfirm={() => void forget()}
/>
