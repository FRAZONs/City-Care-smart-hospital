import React from 'react';
import {createRoot} from 'react-dom/client';
import '@astryxdesign/core/reset.css';
import '@astryxdesign/core/astryx.css';
import {Theme} from '@astryxdesign/core/theme';
import {themes, defaultThemeSlug} from './astryx-themes';
import App from './App.jsx';
createRoot(document.getElementById('root')).render(<Theme theme={themes[defaultThemeSlug]}><App /></Theme>);
