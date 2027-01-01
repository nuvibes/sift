// quirk: Password managers ignore autocomplete="off", and each reads an opt-out attribute of its own
export const NOT_A_CREDENTIAL = {
	'data-1p-ignore': '',
	'data-lpignore': 'true',
	'data-bwignore': '',
	'data-form-type': 'other'
} as const;
