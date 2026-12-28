<script lang="ts">
	/* More: who is signed in, every section of Settings, and Sign out at the foot, as a list at
	 * its own address. */
	import { phoneWidth } from '$lib/components/common/phone-width.svelte';
	import SectionHeading from '$lib/components/common/SectionHeading.svelte';
	import DestinationList, { type Destination } from '$lib/components/shell/DestinationList.svelte';
	import TurboModeRow from '$lib/components/shell/TurboModeRow.svelte';
	import PageFrame from '$lib/components/shell/PageFrame.svelte';
	import PageHeader from '$lib/components/shell/PageHeader.svelte';
	import Envelope from '$lib/components/shell/Envelope.svelte';
	import { hiddenPress, vault } from '$lib/shell/vault.svelte';
	import { session } from '$lib/shell/session.svelte';
	import { SETTINGS_GROUPS } from '$lib/settings-ui/sections';
	import ActionRow from '$lib/settings-ui/ActionRow.svelte';
	import { SIGN_OUT, WHO } from '$lib/settings-ui/Profile.search';
	import { openSettingsInstead } from '$lib/settings-ui/settings-view';
	import { signOut } from '$lib/shell/sign-out';

	/* The groups a guest can open, for the reason the Settings list gives: the server refuses
	   the rest, and a door that will not open is worse than none. */
	const groups = $derived(
		SETTINGS_GROUPS.map((group) => ({
			heading: group.heading,
			rows: group.sections
				.filter((section) => !section.admin || session.isAdmin)
				.filter((section) => !section.desk || !phoneWidth.yes)
				.map((section): Destination => ({
					id: section.id,
					href: `/settings/${section.id}`,
					label: (phoneWidth.yes && section.phoneLabel) || section.label,
					icon: section.icon,
					open: (event) => openSettingsInstead(event, section.id)
				}))
		})).filter((group) => group.rows.length > 0)
	);

	let leaving = $state(false);

	async function leave() {
		leaving = true;
		try {
			await signOut();
		} finally {
			leaving = false;
		}
	}
</script>

<svelte:head><title>More</title></svelte:head>

<PageFrame measure>
	{#snippet header()}
		<PageHeader title="More" icon="more_vert">
			{#snippet lede()}
				{#if session.viewer}{WHO.label} <strong>{session.viewer.username}</strong>{/if}
			{/snippet}
		</PageHeader>
	{/snippet}

	<div class="section-stack">
		{#if phoneWidth.yes}<Envelope row />{/if}
		<!-- The rail's leaf or bolt, on the device that has no rail; nothing while it has nothing to say. -->
		<TurboModeRow />
		<!-- The desk's bar holds this press; nothing until the server has said which way it is. -->
		{#if phoneWidth.yes && vault.loaded}
			<ActionRow
				label="Hidden"
				icon={hiddenPress.icon}
				action={hiddenPress.label}
				onclick={hiddenPress.press}
			/>
		{/if}
		<SectionHeading>Settings</SectionHeading>
		{#each groups as group (group.heading)}
			<SectionHeading band>{group.heading}</SectionHeading>
			<DestinationList items={group.rows} label={group.heading} />
		{/each}

		<!-- The row Settings > Profile ends with, in the same words and in the same place, at the
		     foot: one way to sign out, drawn the same wherever it is offered, and last, where a
		     thumb reaching for a section never lands on it. -->
		<SectionHeading>{SIGN_OUT.name}</SectionHeading>
		<ActionRow
			label={SIGN_OUT.row}
			help={session.isAdmin ? SIGN_OUT.help : SIGN_OUT.helpGuest}
			action={SIGN_OUT.action}
			busy={leaving}
			onclick={() => void leave()}
		/>
	</div>
</PageFrame>
