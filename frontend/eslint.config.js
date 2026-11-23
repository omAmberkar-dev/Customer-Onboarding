import js from '@eslint/js'
import globals from 'globals'
import react from 'eslint-plugin-react'
import reactHooks from 'eslint-plugin-react-hooks'
import reactRefresh from 'eslint-plugin-react-refresh'

export default [
  // src/las/src is LAS's own form code, copied as it is (src/las/LasForms.jsx): linted by LAS, not changed here. The
  // portal's two files in it (the API stand-in and the PledgedLines placeholder) are linted as the portal's.
  { ignores: ['dist', 'src/las/src/**', '!src/las/src/api/endpoints.js', '!src/las/src/forms/PledgedLines.jsx'] },
  js.configs.recommended,
  {
    files: ['**/*.{js,jsx}'],
    languageOptions: {
      ecmaVersion: 2022,
      globals: globals.browser,
      parserOptions: { ecmaVersion: 'latest', ecmaFeatures: { jsx: true }, sourceType: 'module' },
    },
    plugins: {
      react,
      'react-hooks': reactHooks,
      'react-refresh': reactRefresh,
    },
    rules: {
      ...react.configs.recommended.rules,
      'react/react-in-jsx-scope': 'off',
      'react/prop-types': 'off',
      ...reactHooks.configs['recommended-latest'].rules,
      ...reactRefresh.configs.vite.rules,
    },
    settings: { react: { version: 'detect' } },
  },
  // Build-time scripts run in Node, not the browser.
  { files: ['scripts/**/*.mjs'], languageOptions: { globals: globals.node } },
]
