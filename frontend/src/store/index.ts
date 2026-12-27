import { configureStore } from '@reduxjs/toolkit';
import { useDispatch, useSelector, type TypedUseSelectorHook } from 'react-redux';
import { lumiApi } from '../api/lumiApi';
import connectionReducer from './connectionSlice';

export const store = configureStore({
  reducer: {
    connection: connectionReducer,
    [lumiApi.reducerPath]: lumiApi.reducer,
  },
  middleware: (getDefaultMiddleware) => getDefaultMiddleware().concat(lumiApi.middleware),
});

export type RootState = ReturnType<typeof store.getState>;
export type AppDispatch = typeof store.dispatch;

export const useAppDispatch: () => AppDispatch = useDispatch;
export const useAppSelector: TypedUseSelectorHook<RootState> = useSelector;
