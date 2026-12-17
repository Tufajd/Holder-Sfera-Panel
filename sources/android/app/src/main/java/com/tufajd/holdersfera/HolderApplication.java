package com.tufajd.holdersfera;

import android.app.Application;
import android.content.Context;

public class HolderApplication extends Application {

    private static Context appContext;

    @Override
    public void onCreate() {
        super.onCreate();
        appContext = getApplicationContext();
    }

    static Context getContext() {
        return appContext;
    }
}
