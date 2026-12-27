<script lang="ts">
	/*
	 * The way from the sharing panel to User Management. Settings opens under the panel, so the panel
	 * goes first, and choices not applied are asked about before they are lost.
	 */
	import { ConfirmDialog, SettingLink } from '$lib/components/common';

	interface Props {
		/** How many choices are not applied. */
		changes: number;
		/** Closes the panel, its choices thrown away. */
		onleave: () => void;
	}

	let { changes, onleave }: Props = $props();

	let asking = $state(false);
	/* Held from the press, so the question reads the same while it closes. */
	let losing = $state(0);
	let onward: () => void = () => {};

	function leaveFor(go: () => void) {
		onward = go;
		losing = changes;
		if (losing > 0) asking = true;
		else leave();
	}

	function leave() {
		onleave();
		onward();
	}
</script>

<!-- Joined to the link: a space here would stand before the sentence's full stop. -->
<SettingLink section="users" before={leaveFor}>User Management</SettingLink><ConfirmDialog
	bind:open={asking}
	title="Leave without applying your sharing changes?"
	consequence={losing === 1
		? "You chose 1 change and haven't applied it. If you leave now, the change is lost."
		: `You chose ${losing.toLocaleString()} changes and haven't applied them. If you leave now, the changes are lost.`}
	confirmLabel="Leave"
	onconfirm={leave}
/>
