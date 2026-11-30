package com.spoolsync.app.ui

import android.content.Context
import android.nfc.Tag
import androidx.compose.foundation.layout.padding
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.CheckCircle
import androidx.compose.material.icons.filled.List
import androidx.compose.material.icons.filled.Search
import androidx.compose.material.icons.filled.Settings
import androidx.compose.material.icons.filled.Star
import androidx.compose.material3.Icon
import androidx.compose.material3.NavigationBar
import androidx.compose.material3.NavigationBarItem
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.ui.Modifier
import androidx.navigation.NavGraph.Companion.findStartDestination
import androidx.navigation.compose.NavHost
import androidx.navigation.compose.composable
import androidx.navigation.compose.currentBackStackEntryAsState
import androidx.navigation.compose.rememberNavController
import kotlinx.coroutines.flow.StateFlow

@Composable
fun AppNav(context: Context, tags: StateFlow<Tag?>) {
    val navController = rememberNavController()
    val backStackEntry by navController.currentBackStackEntryAsState()
    val currentRoute = backStackEntry?.destination?.route

    val selected = when {
        currentRoute == "inventory" -> 0
        currentRoute == Routes.SETUP -> 1
        currentRoute == "presets" -> 2
        currentRoute == Routes.SCAN -> 3
        currentRoute == "settings" -> 4
        else -> 0
    }

    fun navigateBottom(route: String) {
        if (currentRoute == route) return
        navController.navigate(route) {
            popUpTo(navController.graph.findStartDestination().id) {
                saveState = true
            }
            launchSingleTop = true
            restoreState = true
        }
    }

    Scaffold(
        bottomBar = {
            NavigationBar {
                NavigationBarItem(
                    selected = selected == 0,
                    onClick = { navigateBottom("inventory") },
                    icon = { Icon(Icons.Filled.List, contentDescription = "Inventory") },
                    label = { Text("Inventory") }
                )
                NavigationBarItem(
                    selected = selected == 1,
                    onClick = { navigateBottom(Routes.SETUP) },
                    icon = { Icon(Icons.Filled.CheckCircle, contentDescription = "Set up") },
                    label = { Text("Set up") }
                )
                NavigationBarItem(
                    selected = selected == 2,
                    onClick = { navigateBottom("presets") },
                    icon = { Icon(Icons.Filled.Star, contentDescription = "Presets") },
                    label = { Text("Presets") }
                )
                NavigationBarItem(
                    selected = selected == 3,
                    onClick = { navigateBottom(Routes.SCAN) },
                    icon = { Icon(Icons.Filled.Search, contentDescription = "Scan") },
                    label = { Text("Scan") }
                )
                NavigationBarItem(
                    selected = selected == 4,
                    onClick = { navigateBottom("settings") },
                    icon = { Icon(Icons.Filled.Settings, contentDescription = "Settings") },
                    label = { Text("Settings") }
                )
            }
        }
    ) { padding ->
        NavHost(
            navController = navController,
            startDestination = "inventory",
            modifier = Modifier.padding(padding)
        ) {
            composable("inventory") {
                InventoryScreen(context) { route -> navController.navigate(route) }
            }
            composable("presets") {
                PresetsScreen(context)
            }
            composable(Routes.SETUP) {
                SetupScreen(context) { route -> navController.navigate(route) }
            }
            composable(Routes.SCAN) {
                ScanScreen(context = context, tags = tags) { route -> navController.navigate(route) }
            }
            composable(Routes.WRITE) { backStackEntry ->
                val spoolId = backStackEntry.arguments?.getString("id")?.toIntOrNull() ?: 0
                WriteScreen(context, tags, spoolId) { navController.popBackStack() }
            }
            composable("settings") {
                SettingsScreen(context)
            }
            composable(Routes.SPOOL) { backStackEntry ->
                val spoolId = backStackEntry.arguments?.getString("id")?.toIntOrNull() ?: 0
                SpoolDetailScreen(
                    context, spoolId, tags,
                    onScanned = { id ->
                        // Replace this spool page rather than stacking one per scan.
                        navController.navigate(Routes.spool(id)) {
                            popUpTo(Routes.SPOOL) { inclusive = true }
                        }
                    }
                ) { route -> navController.navigate(route) }
            }
            composable("new") {
                NewSpoolScreen(context) { route -> navController.navigate(route) }
            }
        }
    }
}
