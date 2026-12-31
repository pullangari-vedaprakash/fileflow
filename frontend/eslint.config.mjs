import js from '@eslint/js'
import globals from 'globals'
import react from 'eslint-plugin-react'

export default [{
  files: ['src/**/*.{js,mjs}'],
  languageOptions: {globals: globals.browser, parserOptions: {ecmaFeatures: {jsx: true}}},
  plugins: {react},
  rules: {...js.configs.recommended.rules, 'react/jsx-uses-vars': 'error',
    'react/jsx-uses-react': 'error', 'react/jsx-no-undef': 'error',
    'react/jsx-key': 'error', 'react/jsx-no-duplicate-props': 'error'}
}]

