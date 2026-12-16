'use strict';
const { contextBridge, ipcRenderer } = require('electron');

contextBridge.exposeInMainWorld('routeflip', Object.freeze({
  getState: () => ipcRenderer.invoke('routeflip:state'),
  install: () => ipcRenderer.invoke('routeflip:install'),
  setMode: mode => ipcRenderer.invoke('routeflip:mode', mode),
  restore: () => ipcRenderer.invoke('routeflip:restore'),
  getTheme: () => ipcRenderer.invoke('routeflip:theme'),
  setTheme: theme => ipcRenderer.invoke('routeflip:set-theme', theme),
  getInfo: () => ipcRenderer.invoke('routeflip:info'),
  minimize: () => ipcRenderer.send('routeflip:minimize'),
  close: () => ipcRenderer.send('routeflip:close'),
}));
