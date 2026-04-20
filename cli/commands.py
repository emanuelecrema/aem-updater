import argparse
from pathlib import Path

from storage.instances_config_repository import InstancesConfigRepository


def _invalidate_sdk_cache_if_version_changed(ctx, latest_verified_aem_version: str) -> None:
    previous_latest_verified = ctx.state_repository.load_version(
        key="latest_verified_aem_version"
    )
    if previous_latest_verified and previous_latest_verified != latest_verified_aem_version:
        ctx.updater_service.clear_sdk_cache()
        ctx.state_repository.delete_key("cached_aem_sdk_version")
        print(
            "Latest verified AEM changed "
            f"({previous_latest_verified} -> {latest_verified_aem_version}). "
            "SDK cache cleared and cache version state reset."
        )

def run_cli(ctx) -> int:
    parser = argparse.ArgumentParser(
        prog="aem-release-checker",
        description="Check public releases of AEM Cloud Service."
    )

    parser.add_argument(
        "--instances-file",
        metavar="PATH",
        help=f"Path to the JSON file listing local AEM instances (default: {ctx.config.instances_file_path})."
    )

    parser.add_argument(
        "--latest",
        action="store_true",
        help="Print the latest feature release found."
    )

    parser.add_argument(
        "--latest-maintenance",
        action="store_true",
        help="Print the latest maintenance release found."
    )

    parser.add_argument(
        "--check-updates",
        action="store_true",
        help="Compare the latest feature release with the one saved locally."
    )

    parser.add_argument(
        "--check-maintenance-updates",
        action="store_true",
        help="Compare the latest maintenance release with the one saved locally."
    )

    parser.add_argument(
        "--status",
        action="store_true",
        help="Show the local version of each AEM instance listed in the instances file."
    )

    parser.add_argument(
        "--compare-instances",
        action="store_true",
        help="Compare all local instances against the latest feature and maintenance releases."
    )

    parser.add_argument(
        "--upgrade-outdated",
        action="store_true",
        help="Automatically download the latest SDK and prepare update folders for outdated instances."
    )

    parser.add_argument(
        "--gui",
        action="store_true",
        help="Open a desktop UI with the configured AEM instances table."
    )

    args = parser.parse_args()

    if args.gui:
        from gui.app import launch_gui

        return launch_gui(ctx, instances_file=args.instances_file)

    if args.latest:
        release = ctx.release_service.get_latest_release()
        if not release:
            print("No release found.")
            return 1

        print(release.version)
        if release.url:
            print(release.url)
        return 0

    if args.latest_maintenance:
        release = ctx.release_service.get_latest_maintenance_release()
        if not release:
            print("No maintenance release found.")
            return 1

        print(release.version)
        if release.url:
            print(release.url)
        return 0

    if args.check_updates:
        result = ctx.release_service.check_updates()

        if result.latest_release is None:
            print("No release found.")
            return 1

        if result.is_new:
            print(f"New release found: {result.latest_release.version}")
        else:
            print(f"No updates. Latest release: {result.latest_release.version}")

        return 0

    if args.check_maintenance_updates:
        result = ctx.release_service.check_maintenance_updates()

        if result.latest_release is None:
            print("No maintenance release found.")
            return 1

        if result.is_new:
            print(f"New maintenance release found: {result.latest_release.version}")
        else:
            print(f"No updates. Latest maintenance release: {result.latest_release.version}")

        return 0

    if args.status:
        instances_file = args.instances_file or ctx.config.instances_file_path
        repo = (
            InstancesConfigRepository(instances_file)
            if args.instances_file
            else ctx.instances_config_repository
        )
        instances = repo.load()
        if not instances:
            print("No instances found in the instances file.")
            return 0

        for instance in instances:
            name = instance.name or instance.instance_dir().name
            version = ctx.local_instance_service.get_version(instance)
            version_str = version if version else "unknown"
            print(f"{name}")
            print(f"  Path:          {instance.path}")
            print(f"  Local version: {version_str}")

        return 0

    if args.compare_instances:
        instances_file = args.instances_file or ctx.config.instances_file_path
        repo = (
            InstancesConfigRepository(instances_file)
            if args.instances_file
            else ctx.instances_config_repository
        )
        instances = repo.load()
        if not instances:
            print("No instances found in the instances file.")
            return 0

        latest_feature = ctx.release_service.get_latest_release()
        if latest_feature is None:
            print("No feature release found.")
            return 1

        latest_feature_train = ctx.local_instance_service.extract_feature_train(
            latest_feature.version
        )
        if latest_feature_train is None:
            print(f"Could not parse latest feature release: {latest_feature.version}")
            return 1

        latest_maintenance = ctx.release_service.get_latest_maintenance_release()
        if latest_maintenance is None:
            print("No maintenance release found.")
            return 1

        latest_number = ctx.local_instance_service.extract_maintenance_number(
            latest_maintenance.version
        )
        if latest_number is None:
            print(
                f"Could not parse latest maintenance release: {latest_maintenance.version}"
            )
            return 1

        latest_verified_aem_version = f"{latest_feature_train}.{latest_number}"
        _invalidate_sdk_cache_if_version_changed(ctx, latest_verified_aem_version)
        ctx.state_repository.save_version(
            latest_verified_aem_version,
            key="latest_verified_aem_version",
        )

        latest_feature_tuple = ctx.local_instance_service.feature_train_to_tuple(
            latest_feature_train
        )
        if latest_feature_tuple is None:
            print(f"Could not parse latest feature train: {latest_feature_train}")
            return 1

        print(f"Latest feature release:     {latest_feature.version} (train {latest_feature_train})")
        print(f"Latest maintenance release: {latest_maintenance.version}")
        print("")

        for instance in instances:
            name = instance.name or instance.instance_dir().name
            local_version = ctx.local_instance_service.get_version(instance)

            if local_version is None:
                status = "UNKNOWN"
                feature_details = "local version not found"
                maintenance_details = "local version not found"
            else:
                local_feature_train = ctx.local_instance_service.extract_feature_train(
                    local_version
                )
                local_feature_tuple = (
                    ctx.local_instance_service.feature_train_to_tuple(local_feature_train)
                    if local_feature_train
                    else None
                )
                local_number = ctx.local_instance_service.extract_maintenance_number(
                    local_version
                )

                feature_outdated = False
                maintenance_outdated = False

                if local_feature_train is None or local_feature_tuple is None:
                    feature_details = (
                        f"unrecognized local feature format: {local_version}"
                    )
                elif local_feature_tuple < latest_feature_tuple:
                    feature_outdated = True
                    feature_details = (
                        f"local {local_feature_train} < latest {latest_feature_train}"
                    )
                elif local_feature_tuple == latest_feature_tuple:
                    feature_details = (
                        f"local {local_feature_train} = latest {latest_feature_train}"
                    )
                else:
                    feature_details = (
                        f"local {local_feature_train} > latest {latest_feature_train}"
                    )

                if local_number is None:
                    maintenance_details = (
                        f"unrecognized local maintenance format: {local_version}"
                    )
                elif local_number < latest_number:
                    maintenance_outdated = True
                    maintenance_details = (
                        f"local {local_number} < latest {latest_number}"
                    )
                elif local_number == latest_number:
                    maintenance_details = (
                        f"local {local_number} = latest {latest_number}"
                    )
                else:
                    maintenance_details = (
                        f"local {local_number} > latest {latest_number}"
                    )

                if local_feature_tuple is None and local_number is None:
                    status = "UNKNOWN"
                elif feature_outdated or maintenance_outdated:
                    status = "OUTDATED"
                elif (
                    local_feature_tuple is not None
                    and local_feature_tuple == latest_feature_tuple
                    and local_number is not None
                    and local_number == latest_number
                ):
                    status = "UP-TO-DATE"
                else:
                    status = "AHEAD"

            print(f"{name}: {status}")
            print(f"  Path:          {instance.path}")
            print(f"  Local version: {local_version or 'unknown'}")
            print(f"  Feature:       {feature_details}")
            print(f"  Maintenance:   {maintenance_details}")

        return 0

    if args.upgrade_outdated:
        instances_file = args.instances_file or ctx.config.instances_file_path
        repo = (
            InstancesConfigRepository(instances_file)
            if args.instances_file
            else ctx.instances_config_repository
        )
        instances = repo.load()
        if not instances:
            print("No instances found in the instances file.")
            return 0

        latest_feature = ctx.release_service.get_latest_release()
        if latest_feature is None:
            print("No feature release found.")
            return 1

        latest_feature_train = ctx.local_instance_service.extract_feature_train(
            latest_feature.version
        )
        if latest_feature_train is None:
            print(f"Could not parse latest feature release: {latest_feature.version}")
            return 1

        latest_maintenance = ctx.release_service.get_latest_maintenance_release()
        if latest_maintenance is None:
            print("No maintenance release found.")
            return 1

        latest_number = ctx.local_instance_service.extract_maintenance_number(
            latest_maintenance.version
        )
        if latest_number is None:
            print(
                f"Could not parse latest maintenance release: {latest_maintenance.version}"
            )
            return 1

        latest_verified_aem_version = f"{latest_feature_train}.{latest_number}"
        _invalidate_sdk_cache_if_version_changed(ctx, latest_verified_aem_version)
        ctx.state_repository.save_version(
            latest_verified_aem_version,
            key="latest_verified_aem_version",
        )

        latest_feature_tuple = ctx.local_instance_service.feature_train_to_tuple(
            latest_feature_train
        )
        if latest_feature_tuple is None:
            print(f"Could not parse latest feature train: {latest_feature_train}")
            return 1

        outdated_instances = []
        for instance in instances:
            local_version = ctx.local_instance_service.get_version(instance)
            if local_version is None:
                continue

            local_feature_train = ctx.local_instance_service.extract_feature_train(
                local_version
            )
            local_feature_tuple = (
                ctx.local_instance_service.feature_train_to_tuple(local_feature_train)
                if local_feature_train
                else None
            )
            local_number = ctx.local_instance_service.extract_maintenance_number(
                local_version
            )

            feature_outdated = (
                local_feature_tuple is not None and local_feature_tuple < latest_feature_tuple
            )
            maintenance_outdated = (
                local_number is not None and local_number < latest_number
            )

            if feature_outdated or maintenance_outdated:
                outdated_instances.append(instance)

        if not outdated_instances:
            print("All instances are already up-to-date.")
            return 0

        sdk_jar = None
        cached_aem_sdk_version = ctx.state_repository.load_version(
            key="cached_aem_sdk_version"
        )
        if cached_aem_sdk_version == latest_verified_aem_version:
            sdk_jar = ctx.updater_service.get_cached_sdk_jar(
                latest_feature_train, latest_number
            )
            if sdk_jar:
                print("Cache hit: browser skipped.")
                print(f"Using cached SDK jar: {sdk_jar}")

        if sdk_jar is None:
            print(
                "Opening Adobe Software Distribution in an automated browser session. "
                "If login is required, complete it in the opened window; the program "
                "will continue automatically and download the SDK jar."
            )

            try:
                sdk_jar = ctx.updater_service.download_sdk_jar(
                    latest_feature_train, latest_number
                )
            except RuntimeError as exc:
                print(str(exc))
                return 1

        # Persist state only after a successful SDK download.
        ctx.state_repository.save_version(
            latest_verified_aem_version,
            key="cached_aem_sdk_version",
        )

        print(f"Using SDK jar: {sdk_jar}")
        print("")

        # TODO - use UI to let user select which outdated instances to prepare, instead of preparing all by default.
        for instance in outdated_instances:
            target_jar = ctx.updater_service.prepare_instance_update(instance, sdk_jar)
            print(f"Prepared: {target_jar}")
            pid = ctx.updater_service.start_prepared_instance(target_jar)
            print(f"Started AEM in {target_jar.parent} (PID: {pid})")
            print("Waiting for AEM initialization on port 4502...")
            initialized = ctx.updater_service.wait_prepared_instance_initialized(pid)
            if initialized:
                print(f"AEM initialized in {target_jar.parent} (PID: {pid})")
            else:
                print(
                    f"AEM did not initialize within timeout or exited early (PID: {pid})."
                )
            ctx.updater_service.stop_prepared_instance(pid)
            print(f"Stopped AEM in {target_jar.parent} (PID: {pid})")
            print(f"Transferring content from {instance.path} to {target_jar.parent}...")
            ctx.updater_service.run_oak_upgrade(instance, target_jar.parent)
            print("Content transfer completed.")

            backup_path = ctx.updater_service.swap_instance_folders(instance, target_jar.parent)
            print(f"Folders swapped. Backup: {backup_path}")

        print("")
        print("Update preparation completed.")
        print("Each outdated instance now has been moved to its original path. Old folder backed up with _backup_<timestamp> suffix.")
        return 0

    parser.print_help()
    return 0