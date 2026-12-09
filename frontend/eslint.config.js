import js from '@eslint/js'
import hooks from 'eslint-plugin-react-hooks'
import tseslint from 'typescript-eslint'

export default [
  { ignores: ['dist'] },
  js.configs.recommended,
  { files: ['public/sw.js'], languageOptions: { globals: {
    self: 'readonly', URL: 'readonly', caches: 'readonly', fetch: 'readonly',
  } } },
  ...tseslint.configs.recommended,
  { files: ['src/**/*.{ts,tsx}'], ...hooks.configs.flat.recommended },
]
